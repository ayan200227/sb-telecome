"""Operator-only account recovery and incident actions: unlock, reset MFA, revoke sessions, disable or enable an account.

Run on the server with access to the database, for example:
    python -m app.account_recovery --email admin@example.com --unlock --reset-mfa
    python -m app.account_recovery --email admin@example.com --disable --revoke-sessions

There is no HTTP endpoint for this on purpose. Every run is recorded in the audit log.
It does not change passwords; users reset those through the portal's reset link.
"""

import argparse

from datetime import datetime, timezone

from app.audit import audit
from app.database import SessionLocal
from app.models import RefreshSession, User


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Unlock an account or reset its MFA enrolment.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--unlock", action="store_true", help="Clear lockout and the failed-attempt counter.")
    parser.add_argument("--reset-mfa", action="store_true", help="Disable TOTP and recovery codes so the user can enrol again.")
    parser.add_argument("--revoke-sessions", action="store_true", help="End every active session for this account.")
    parser.add_argument("--disable", action="store_true", help="Deactivate the account (use during an incident).")
    parser.add_argument("--enable", action="store_true", help="Reactivate a deactivated account.")
    args = parser.parse_args(argv)
    if not any([args.unlock, args.reset_mfa, args.revoke_sessions, args.disable, args.enable]):
        parser.error("choose at least one action")
    if args.disable and args.enable:
        parser.error("--disable and --enable cannot be combined")

    email = args.email.strip().lower()
    with SessionLocal() as db:
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            raise SystemExit("No account with that email.")
        actions = []
        if args.unlock:
            user.failed_login_count = 0
            user.locked_until = None
            actions.append("unlock")
        if args.reset_mfa:
            user.mfa_enabled = False
            user.mfa_secret = None
            user.mfa_last_counter = None
            user.mfa_recovery_hashes = None
            actions.append("reset_mfa")
        if args.revoke_sessions:
            now = datetime.now(timezone.utc)
            for session in db.query(RefreshSession).filter(RefreshSession.user_id == user.id, RefreshSession.revoked_at.is_(None)):
                session.revoked_at = now
            actions.append("revoke_sessions")
        if args.disable:
            user.is_active = False
            actions.append("disable")
        if args.enable:
            user.is_active = True
            actions.append("enable")
        audit(db, None, "account.recovery", target=email, detail="operator: " + ", ".join(actions))
        db.commit()
    print(f"Done for {email}: {', '.join(actions)}")


if __name__ == "__main__":
    main()
