"""Authentication services independent of HTTP cookies and routing."""

import asyncio
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from argon2.low_level import Type
from itsdangerous import BadData, URLSafeTimedSerializer
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from inferencegrid.config import Settings
from inferencegrid.errors import ServiceError
from inferencegrid.persistence.models import User


def unauthorized() -> ServiceError:
    return ServiceError(401, "UNAUTHENTICATED", "Authentication required.")


class Claims(BaseModel):
    user_id: UUID
    epoch: int
    expires_at: datetime
    csrf_token: str


class Authentication:
    def __init__(self, settings: Settings):
        self.ttl = settings.session_seconds
        self.signer = URLSafeTimedSerializer(
            settings.session_secret.get_secret_value(),
            salt="inferencegrid.session.v1",
            signer_kwargs={"digest_method": hashlib.sha256},
        )
        self.hasher = PasswordHasher(memory_cost=32768, time_cost=3, parallelism=1, type=Type.ID)
        self.slots = asyncio.Semaphore(2)
        self.dummy = self.hasher.hash(secrets.token_urlsafe())

    def issue(self, user: User) -> tuple[Claims, str]:
        claims = Claims(
            user_id=user.id,
            epoch=user.session_epoch,
            expires_at=datetime.now(UTC) + timedelta(seconds=self.ttl),
            csrf_token=secrets.token_urlsafe(32),
        )
        return claims, self.signer.dumps(claims.model_dump(mode="json"))

    def verify(self, value: str | None) -> Claims:
        if not value or len(value) > 2048 or not value.isascii():
            raise unauthorized()
        try:
            claims = Claims.model_validate(self.signer.loads(value, max_age=self.ttl))
        except (BadData, ValidationError):
            raise unauthorized() from None
        if claims.expires_at <= datetime.now(UTC):
            raise unauthorized()
        return claims

    async def register(self, db: AsyncSession, email: str, password: str) -> User:
        async with self.slots:
            encoded = await asyncio.to_thread(self.hasher.hash, password)
        # Resolve duplicate signups atomically, even when two requests race.
        record = await db.scalar(
            insert(User)
            .values(email_normalized=email, password_hash=encoded)
            .on_conflict_do_nothing(constraint="uq_users_email")
            .returning(User)
        )
        if record is None:
            raise ServiceError(409, "EMAIL_TAKEN", "Identity unavailable.")
        return record

    async def login(self, db: AsyncSession, email: str, password: str) -> User:
        user = await db.scalar(select(User).where(User.email_normalized == email))
        # Unknown accounts take the same password-verification path.
        encoded = user.password_hash if user else self.dummy
        async with self.slots:
            try:
                await asyncio.to_thread(self.hasher.verify, encoded, password)
            except VerificationError:
                raise ServiceError(401, "LOGIN_FAILED", "Invalid credentials.") from None
        if user is None or user.disabled_at is not None:
            raise ServiceError(401, "LOGIN_FAILED", "Invalid credentials.")
        return user


async def resolve_user(db: AsyncSession, claims: Claims, *, revoke: bool = False) -> User:
    query = select(User).where(
        User.id == claims.user_id, User.disabled_at.is_(None), User.session_epoch == claims.epoch
    )
    # A shared lock orders authenticated changes before a concurrent logout. Logout
    # takes the exclusive lock immediately to avoid two read-to-write upgrades.
    user = await db.scalar(query.with_for_update(read=not revoke))
    if user is None:
        raise unauthorized()
    return user
