#!/usr/bin/env python3
"""Create an admin-panel account, or reset its password and reactivate it.

Usage (from blackclap_backend/):
    ENV=development python scripts/create_admin.py \
        --email admin@blackclap.com --name "Admin"

The password is prompted for interactively (never pass it on the command line,
where it would land in shell history). Env is loaded by app.core.config.settings
from ../ssot.{ENV}.env, same as the API.
"""

import argparse
import asyncio
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import func, select  # noqa: E402

from app.core.database.session import async_session  # noqa: E402
from app.core.security.password import hash_password  # noqa: E402
from app.modules.admin.models import AdminUser  # noqa: E402

MIN_PASSWORD_LENGTH = 10


async def upsert_admin(email: str, name: str, password: str) -> None:
    async with async_session() as db:
        admin = (
            await db.execute(
                select(AdminUser).where(func.lower(AdminUser.email) == email)
            )
        ).scalar_one_or_none()
        if admin is None:
            db.add(
                AdminUser(
                    email=email,
                    name=name,
                    hashed_password=hash_password(password),
                    is_active=True,
                )
            )
            print(f"[+] Created admin {email}")
        else:
            admin.name = name
            admin.hashed_password = hash_password(password)
            admin.is_active = True
            admin.deleted_at = None
            db.add(admin)
            print(f"[~] Updated admin {email} (password reset, reactivated)")
        await db.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()

    password = getpass.getpass("Password: ")
    if len(password) < MIN_PASSWORD_LENGTH:
        sys.exit(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if getpass.getpass("Confirm password: ") != password:
        sys.exit("Passwords do not match.")

    asyncio.run(upsert_admin(args.email.strip().lower(), args.name.strip(), password))


if __name__ == "__main__":
    main()
