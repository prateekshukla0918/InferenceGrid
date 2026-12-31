"""Local administrator command for a single revocable, owner-only demo login."""

import argparse
import asyncio
import re
import secrets
import sys
from datetime import UTC, datetime

from inferencegrid.authentication import Authentication
from inferencegrid.config import load_settings
from inferencegrid.persistence.database import make_engine
from inferencegrid.persistence.models import User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("issue", "revoke"))
    parser.add_argument("email", nargs="?")
    args = parser.parse_args()
    if args.action == "issue":
        if args.email or not sys.stdout.isatty():
            parser.error("Issue generates a new address. Use a private interactive terminal.")
        email = f"demo-{secrets.token_hex(10)}@example.org"
    else:
        email = args.email or ""
        if not re.fullmatch(r"demo-[0-9a-f]{20}@example\.org", email):
            parser.error("Provide the issued demo address.")
    cfg = load_settings()
    engine = make_engine(cfg)
    try:
        async with async_sessionmaker(engine).begin() as db:
            if args.action == "issue":
                password = secrets.token_urlsafe(24)
                await Authentication(cfg).register(db, email, password)
            else:
                user = await db.scalar(
                    select(User)
                    .where(User.email_normalized == email, User.role == "owner")
                    .with_for_update()
                )
                if not user:
                    raise SystemExit("Demo owner not found.")
                user.disabled_at = datetime.now(UTC)
                user.session_epoch += 1
        if args.action == "issue":
            print(email, password)
        else:
            print("Demo owner disabled and sessions revoked.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
