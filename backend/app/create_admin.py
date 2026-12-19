"""One-time CLI helper to create the first administrator account.

Set INITIAL_ADMIN_EMAIL and INITIAL_ADMIN_PASSWORD in the environment, then run:
    python -m app.create_admin
Do not expose this helper as a public HTTP endpoint.
"""

import os

from sqlalchemy.exc import IntegrityError

from app.database import Base, SessionLocal, engine
from app.models import User
from app.security import hash_password


def main() -> None:
    email = os.environ.get("INITIAL_ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("INITIAL_ADMIN_PASSWORD", "")
    if not email or "@" not in email:
        raise SystemExit("Set a valid INITIAL_ADMIN_EMAIL environment variable.")
    if len(password) < 12:
        raise SystemExit("INITIAL_ADMIN_PASSWORD must be at least 12 characters.")

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if db.query(User).filter(User.email == email).first():
            raise SystemExit("That account already exists; no changes made.")
        db.add(User(email=email, password_hash=hash_password(password), is_admin=True))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise SystemExit("Could not create administrator; check whether the account already exists.")
    print(f"Administrator created: {email}")


if __name__ == "__main__":
    main()
