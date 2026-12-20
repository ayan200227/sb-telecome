import pytest

from app import firmware_worker as fw
from tests.conftest import make_model


def test_unverified_hardware_cannot_be_built(api, admin):
    model = make_model(api.client, admin)
    r = api.client.post("/firmware/builds", json={"router_model_id": model["id"], "openwrt_version": "23.05.5"}, headers=admin)
    assert r.status_code == 409


def test_verification_enables_builds_and_can_be_revoked(api, admin):
    model = make_model(api.client, admin)
    short = api.client.post(f"/router-models/{model['id']}/verify", json={"flash_layout": "16M", "evidence": "too short"}, headers=admin)
    assert short.status_code == 422
    ok = api.client.post(f"/router-models/{model['id']}/verify", json={"flash_layout": "16M NOR", "evidence": "OpenWrt ToH entry and a tested sysupgrade on a physical unit"}, headers=admin)
    assert ok.status_code == 200
    build = api.client.post("/firmware/builds", json={"router_model_id": model["id"], "openwrt_version": "23.05.5", "packages": ["curl", "curl", "luci"]}, headers=admin)
    assert build.status_code == 201 and build.json()["status"] == "queued" and build.json()["packages"] == ["curl", "luci"]
    assert api.client.get("/firmware/builds", headers=admin).json()[0]["id"] == build.json()["id"]
    assert api.client.get(f"/firmware/builds/{build.json()['id']}/artifact", headers=admin).status_code == 404
    api.client.post(f"/router-models/{model['id']}/unverify", headers=admin)
    assert api.client.post("/firmware/builds", json={"router_model_id": model["id"], "openwrt_version": "23.05.5"}, headers=admin).status_code == 409


@pytest.mark.parametrize("bad", ["snapshot", "23.05", "../../etc", "23.05.5; rm -rf /"])
def test_build_rejects_unpinned_or_malicious_versions(api, admin, bad):
    model = make_model(api.client, admin)
    api.client.post(f"/router-models/{model['id']}/verify", json={"flash_layout": "16M NOR", "evidence": "x" * 30}, headers=admin)
    assert api.client.post("/firmware/builds", json={"router_model_id": model["id"], "openwrt_version": bad}, headers=admin).status_code == 422


@pytest.mark.parametrize("bad", ["Bad Pkg", "pkg;rm", "-x", "a" * 80])
def test_build_rejects_malicious_package_names(api, admin, bad):
    model = make_model(api.client, admin)
    api.client.post(f"/router-models/{model['id']}/verify", json={"flash_layout": "16M NOR", "evidence": "x" * 30}, headers=admin)
    assert api.client.post("/firmware/builds", json={"router_model_id": model["id"], "openwrt_version": "23.05.5", "packages": [bad]}, headers=admin).status_code == 422


def test_worker_url_and_checksum_helpers():
    directory, sums = fw.imagebuilder_urls("23.05.5", "ath79/generic")
    assert directory == "https://downloads.openwrt.org/releases/23.05.5/targets/ath79/generic" and sums.endswith("/sha256sums")
    with pytest.raises(fw.BuildError):
        fw.imagebuilder_urls("snapshot", "ath79/generic")
    with pytest.raises(fw.BuildError):
        fw.imagebuilder_urls("23.05.5", "../evil")
    digest = "a" * 64
    listing = f"{'b' * 64} *openwrt-sdk.tar.xz\n{digest} *openwrt-imagebuilder-23.05.5-ath79-generic.Linux-x86_64.tar.xz\n"
    assert fw.find_imagebuilder(listing, "23.05.5", "ath79/generic") == (digest, "openwrt-imagebuilder-23.05.5-ath79-generic.Linux-x86_64.tar.xz")
    with pytest.raises(fw.BuildError):
        fw.find_imagebuilder(listing, "23.05.5", "ramips/mt7621")


def test_worker_make_command_is_a_fixed_argv_without_shell():
    cmd = fw.make_command("tplink_archer-c7-v2", ["luci", "curl"])
    assert cmd == ["make", "image", "PROFILE=tplink_archer-c7-v2", "PACKAGES=curl luci opennds"]
    with pytest.raises(fw.BuildError):
        fw.make_command("bad profile;", [])
    with pytest.raises(fw.BuildError):
        fw.make_command("ok", ["bad pkg"])
