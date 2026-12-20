"""Isolated OpenWrt image-build worker. Run separately from the API:

    python -m app.firmware_worker            # loop forever
    python -m app.firmware_worker --once     # process the queue once and exit

Run it as an unprivileged user in a container/VM with no access to API secrets. It downloads the
pinned official ImageBuilder for the exact release/target, verifies its SHA-256 against the
release's sha256sums file, builds with a fixed profile and package list (no shell involved),
and records the image checksum and build log. Needs: tar (with zstd support), make, gcc and the usual ImageBuilder host tools.

Before any ImageBuilder is used, the release's sha256sums.sig is verified against the OpenWrt usign public key
configured in FIRMWARE_USIGN_PUBKEY_PATH. The worker refuses to build without that key.
"""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from sqlalchemy import select, update

from app.config import settings
from app.usign import UsignError, verify_usign
from app.database import Base, SessionLocal, engine
from app.firmware import PACKAGE_RE, PROFILE_RE, TARGET_RE, VERSION_RE
from app.models import FirmwareBuild, RouterModel
from app.timeutil import utcnow

BASE_URL = "https://downloads.openwrt.org/releases"
MAX_DOWNLOAD_BYTES = 600 * 1024 * 1024
BUILD_TIMEOUT_SECONDS = 3600
# Packages every hotspot image should carry; the admin's list is added on top.
DEFAULT_PACKAGES = ["opennds"]


class BuildError(Exception):
    pass


def imagebuilder_urls(version: str, target: str) -> tuple[str, str]:
    """Return (directory URL, sha256sums URL) for a validated release and target."""
    if not VERSION_RE.match(version) or not TARGET_RE.match(target):
        raise BuildError("Refusing to build: invalid OpenWrt version or target")
    directory = f"{BASE_URL}/{version}/targets/{target}"
    return directory, f"{directory}/sha256sums"


def find_imagebuilder(sha256sums: str, version: str, target: str) -> tuple[str, str]:
    """Pick the Linux x86_64 ImageBuilder archive line from a sha256sums file -> (sha256, filename)."""
    stem = f"openwrt-imagebuilder-{version}-{target.replace('/', '-')}.Linux-x86_64.tar."
    for line in sha256sums.splitlines():
        parts = line.strip().split()
        if len(parts) != 2:
            continue
        digest, name = parts[0], parts[1].lstrip("*")
        if name.startswith(stem) and len(digest) == 64:
            return digest.lower(), name
    raise BuildError("ImageBuilder archive not listed in the release sha256sums")


def make_command(profile: str, packages: list[str]) -> list[str]:
    if not PROFILE_RE.match(profile):
        raise BuildError("Invalid profile name")
    wanted = sorted(set(DEFAULT_PACKAGES + packages))
    if not all(PACKAGE_RE.match(p) for p in wanted):
        raise BuildError("Invalid package name")
    return ["make", "image", f"PROFILE={profile}", f"PACKAGES={' '.join(wanted)}"]


def _download(url: str, dest: Path) -> str:
    if not url.startswith("https://downloads.openwrt.org/"):
        raise BuildError("Only official OpenWrt downloads over HTTPS are allowed")
    digest, total = hashlib.sha256(), 0
    with urllib.request.urlopen(url, timeout=60) as response, dest.open("wb") as out:  # nosec B310 - scheme and host are validated just above
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > MAX_DOWNLOAD_BYTES:
                raise BuildError("Download exceeded the size limit")
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest()


def verify_release_signature(sums_path: Path, sig_path: Path) -> None:
    """Refuse to continue unless sha256sums is signed by the configured OpenWrt usign key."""
    if not settings.firmware_usign_pubkey_path:
        raise BuildError("FIRMWARE_USIGN_PUBKEY_PATH is not set; refusing to build unsigned release data")
    try:
        pubkey_text = Path(settings.firmware_usign_pubkey_path).read_text()
    except OSError as exc:
        raise BuildError("usign public key file cannot be read") from exc
    try:
        verify_usign(pubkey_text, sig_path.read_text(), sums_path.read_bytes())
    except UsignError as exc:
        raise BuildError(f"release signature check failed: {exc}") from exc


def build_image(build: FirmwareBuild, model: RouterModel, workdir: Path, artifact_root: Path, log: list[str]) -> tuple[Path, str]:
    directory, sums_url = imagebuilder_urls(build.openwrt_version, model.openwrt_target)
    sums_path = workdir / "sha256sums"
    sig_path = workdir / "sha256sums.sig"
    _download(sums_url, sums_path)
    _download(f"{directory}/sha256sums.sig", sig_path)
    verify_release_signature(sums_path, sig_path)
    log.append("sha256sums signature verified (usign)")
    expected, archive_name = find_imagebuilder(sums_path.read_text(), build.openwrt_version, model.openwrt_target)
    archive = workdir / archive_name
    actual = _download(f"{directory}/{archive_name}", archive)
    if actual != expected:
        raise BuildError("ImageBuilder checksum mismatch; refusing to use it")
    log.append(f"ImageBuilder {archive_name} verified sha256={actual}")

    subprocess.run(["tar", "-xf", str(archive), "-C", str(workdir)], check=True, timeout=900)
    roots = [p for p in workdir.iterdir() if p.is_dir() and p.name.startswith("openwrt-imagebuilder-")]
    if len(roots) != 1:
        raise BuildError("Unexpected ImageBuilder archive layout")
    command = make_command(model.profile, json.loads(build.packages or "[]"))
    log.append("Running: " + " ".join(command))
    result = subprocess.run(command, cwd=roots[0], capture_output=True, text=True, timeout=BUILD_TIMEOUT_SECONDS,
                            env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(workdir)})
    log.append(result.stdout[-4000:] + result.stderr[-4000:])
    if result.returncode != 0:
        raise BuildError(f"make failed with exit code {result.returncode}")

    images = sorted((roots[0] / "bin" / "targets").rglob("*sysupgrade*.bin")) or sorted((roots[0] / "bin" / "targets").rglob("*sysupgrade*"))
    images = [p for p in images if p.is_file() and not p.name.endswith((".manifest", ".buildinfo"))]
    if not images:
        raise BuildError("Build finished but no sysupgrade image was produced")
    destination = artifact_root / f"build-{build.id}"
    destination.mkdir(parents=True, exist_ok=True)
    final = destination / images[0].name
    shutil.copy2(images[0], final)
    sha = hashlib.sha256(final.read_bytes()).hexdigest()
    (destination / "SHA256SUMS").write_text(f"{sha}  {final.name}\n")
    return final, sha


def process_one() -> bool:
    """Claim and run one queued build; returns False when the queue is empty."""
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        candidate = db.scalar(select(FirmwareBuild).where(FirmwareBuild.status == "queued").order_by(FirmwareBuild.id).limit(1))
        if candidate is None:
            return False
        claimed = db.execute(update(FirmwareBuild).where(FirmwareBuild.id == candidate.id, FirmwareBuild.status == "queued")
                             .values(status="running", started_at=utcnow()))
        db.commit()
        if claimed.rowcount != 1:
            return True  # another worker took it
        build = db.get(FirmwareBuild, candidate.id)
        model = db.get(RouterModel, build.router_model_id)
        log: list[str] = []
        try:
            if not model.supported:
                raise BuildError("Router model is no longer verified")
            artifact_root = Path(settings.firmware_artifact_dir).resolve()
            with tempfile.TemporaryDirectory(prefix="sb-fw-") as tmp:
                final, sha = build_image(build, model, Path(tmp), artifact_root, log)
            build.status, build.image_filename, build.image_sha256, build.artifact_path = "succeeded", final.name, sha, str(final)
        except (BuildError, subprocess.SubprocessError, OSError) as exc:
            build.status = "failed"
            log.append(f"ERROR: {exc}")
        build.log = "\n".join(log)[-20000:]
        build.finished_at = utcnow()
        db.commit()
        return True


def main() -> None:
    once = "--once" in sys.argv
    while True:
        worked = process_one()
        if once and not worked:
            return
        if not worked:
            time.sleep(10)


if __name__ == "__main__":
    main()
