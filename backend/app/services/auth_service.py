"""
Authentication & session lifecycle.

* Access tokens: short-lived signed JWTs (15 min by default).
* Refresh tokens: opaque 384-bit random strings; only their SHA-256 is stored. Every refresh
  rotates the token within its family. Re-presenting a rotated token means it was stolen
  (or replayed) - the whole family is revoked and the event is written to the audit ledger.
* Password change / reset and logout-all bump ``users.tokens_valid_after`` so outstanding
  access tokens die immediately, and revoke every refresh token.
* Login successes, failures and lockouts are recorded in the hash-chained audit ledger
  (21 CFR Part 11 §11.300 - controls for identification codes/passwords).
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.exceptions import AuthenticationFailed, DomainError
from app.core.security import (
    create_access_token,
    hash_password,
    hash_password_async,
    verify_password_async,
)
from app.models.session import PasswordResetToken, RefreshToken
from app.models.user import User
from app.services.ledger_service import LedgerService

_DUMMY_HASH = hash_password("timing-equalizer-not-a-real-password")


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


class AuthService:
    # ------------------------------------------------------------------ tokens
    @staticmethod
    async def issue_tokens(
        db: AsyncSession,
        user: User,
        *,
        family_id: uuid.UUID | None = None,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> tuple[str, str, RefreshToken]:
        access = create_access_token(
            subject=str(user.id),
            claims={
                "org_id": str(user.organization_id),
                "role": user.role.name,
                "email": user.email,
            },
        )
        raw_refresh = secrets.token_urlsafe(48)
        row = RefreshToken(
            user_id=user.id,
            family_id=family_id or uuid.uuid4(),
            token_hash=_sha256(raw_refresh),
            expires_at=_now() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            user_agent=(user_agent or "")[:255] or None,
            ip_address=ip_address,
        )
        db.add(row)
        await db.flush()
        return access, raw_refresh, row

    @staticmethod
    async def _revoke_family(db: AsyncSession, family_id: uuid.UUID) -> None:
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=_now())
        )

    @staticmethod
    async def revoke_all_sessions(db: AsyncSession, user: User) -> None:
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=_now())
        )
        user.tokens_valid_after = _now()

    @staticmethod
    async def email_in_use(db: AsyncSession, email: str) -> bool:
        """An email identifies one account across the whole platform (all organizations)."""
        found = await db.execute(select(User.id).where(User.email == email.lower().strip()))
        return found.first() is not None

    # ------------------------------------------------------------------ login
    @classmethod
    async def authenticate(
        cls,
        db: AsyncSession,
        *,
        email: str,
        password: str,
        organization_id: uuid.UUID | None,
    ) -> User:
        stmt = (
            select(User)
            .where(User.email == email.lower().strip())
            .options(selectinload(User.role), selectinload(User.organization))
        )
        if organization_id is not None:
            stmt = stmt.where(User.organization_id == organization_id)
        candidates = list((await db.execute(stmt)).scalars())

        invalid = AuthenticationFailed("Invalid email or password.", code="INVALID_CREDENTIALS")
        if not candidates:
            await verify_password_async(password, _DUMMY_HASH)  # equalize timing for unknown emails
            raise invalid

        now = _now()
        # The same email may exist in several tenants: the password decides which account.
        matched: User | None = None
        for user in candidates:
            if user.locked_until and user.locked_until > now:
                continue
            if await verify_password_async(password, user.password_hash):
                matched = user
                break

        if matched is None:
            for user in candidates:
                await cls._register_failure(db, user, now)
            await db.commit()
            if (
                len(candidates) == 1
                and candidates[0].locked_until
                and candidates[0].locked_until > now
            ):
                minutes = max(1, int((candidates[0].locked_until - now).total_seconds() // 60))
                raise AuthenticationFailed(
                    f"Account locked after repeated failed sign-ins. Try again in {minutes} minute(s).",
                    code="ACCOUNT_LOCKED",
                    status_code=403,
                )
            raise invalid

        if not matched.is_active or matched.organization.status != "ACTIVE":
            raise AuthenticationFailed(
                "Account is not active.", code="ACCOUNT_INACTIVE", status_code=403
            )

        matched.failed_login_attempts = 0
        matched.locked_until = None
        matched.last_login_at = now
        await LedgerService.record(
            db,
            organization_id=matched.organization_id,
            user_id=matched.id,
            action="LOGIN_SUCCEEDED",
            entity_type="USER",
            entity_id=matched.id,
            old_values=None,
            new_values={"email": matched.email},
        )
        return matched

    @staticmethod
    async def _register_failure(db: AsyncSession, user: User, now: datetime) -> None:
        if user.locked_until and user.locked_until > now:
            return
        user.failed_login_attempts += 1
        locked = user.failed_login_attempts >= settings.MAX_FAILED_LOGINS
        if locked:
            user.locked_until = now + timedelta(minutes=settings.LOCKOUT_MINUTES)
            user.failed_login_attempts = 0
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="ACCOUNT_LOCKED" if locked else "LOGIN_FAILED",
            entity_type="USER",
            entity_id=user.id,
            old_values=None,
            new_values={"email": user.email, "locked_until": user.locked_until},
            event_type="security.account_locked" if locked else None,
        )

    # ------------------------------------------------------------------ refresh
    @classmethod
    async def rotate_refresh_token(
        cls, db: AsyncSession, raw_token: str, *, user_agent: str | None, ip_address: str | None
    ) -> tuple[str, str, User]:
        row = (
            await db.execute(
                select(RefreshToken)
                .where(RefreshToken.token_hash == _sha256(raw_token))
                .with_for_update()
            )
        ).scalar_one_or_none()
        invalid = AuthenticationFailed(
            "Refresh token is invalid or expired.", code="INVALID_REFRESH_TOKEN"
        )
        if row is None:
            raise invalid

        user = (
            await db.execute(
                select(User)
                .where(User.id == row.user_id)
                .options(selectinload(User.role), selectinload(User.organization))
            )
        ).scalar_one()

        if row.revoked_at is not None:
            # Reuse of a rotated/revoked token: assume theft, kill the whole session family.
            await cls._revoke_family(db, row.family_id)
            await LedgerService.record(
                db,
                organization_id=user.organization_id,
                user_id=user.id,
                action="REFRESH_TOKEN_REUSE_DETECTED",
                entity_type="USER",
                entity_id=user.id,
                old_values=None,
                new_values={"family_id": row.family_id, "ip_address": ip_address},
                event_type="security.refresh_token_reuse",
            )
            await db.commit()
            raise AuthenticationFailed(
                "Refresh token reuse detected; all sessions in this family were revoked.",
                code="REFRESH_TOKEN_REUSED",
            )
        if row.expires_at <= _now() or not user.is_active or user.organization.status != "ACTIVE":
            raise invalid

        access, new_raw, new_row = await cls.issue_tokens(
            db, user, family_id=row.family_id, user_agent=user_agent, ip_address=ip_address
        )
        row.revoked_at = _now()
        row.replaced_by_id = new_row.id
        return access, new_raw, user

    @classmethod
    async def logout(cls, db: AsyncSession, raw_token: str) -> None:
        row = (
            await db.execute(
                select(RefreshToken).where(RefreshToken.token_hash == _sha256(raw_token))
            )
        ).scalar_one_or_none()
        if row is not None:
            await cls._revoke_family(db, row.family_id)

    # ------------------------------------------------------------------ passwords
    @staticmethod
    async def _validate_new_password(user: User, new_password: str) -> None:
        if await verify_password_async(new_password, user.password_hash):
            raise DomainError(
                "New password must differ from the current one.", code="PASSWORD_REUSE"
            )
        lowered = new_password.lower()
        if user.email.split("@")[0].lower() in lowered:
            raise DomainError("Password must not contain your email name.", code="WEAK_PASSWORD")

    @classmethod
    async def change_password(cls, db: AsyncSession, user: User, current: str, new: str) -> None:
        if not await verify_password_async(current, user.password_hash):
            raise AuthenticationFailed("Current password is incorrect.", code="INVALID_CREDENTIALS")
        await cls._validate_new_password(user, new)
        user.password_hash = await hash_password_async(new)
        user.password_changed_at = _now()
        await cls.revoke_all_sessions(db, user)
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="PASSWORD_CHANGED",
            entity_type="USER",
            entity_id=user.id,
            old_values=None,
            new_values={"sessions_revoked": True},
            event_type="security.password_changed",
        )

    @classmethod
    async def request_password_reset(
        cls, db: AsyncSession, email: str, organization_id: uuid.UUID | None
    ) -> str | None:
        """Creates a single-use reset token. Returns the raw token (for delivery) or None."""
        stmt = select(User).where(User.email == email.lower().strip(), User.is_active.is_(True))
        if organization_id is not None:
            stmt = stmt.where(User.organization_id == organization_id)
        users = list((await db.execute(stmt)).scalars())
        if len(users) != 1:
            return None  # unknown or ambiguous: respond identically, reveal nothing

        user = users[0]
        raw = cls._password_token(
            db, user, timedelta(minutes=settings.PASSWORD_RESET_TOKEN_MINUTES)
        )
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="PASSWORD_RESET_REQUESTED",
            entity_type="USER",
            entity_id=user.id,
            old_values=None,
            new_values={"expires_in_minutes": settings.PASSWORD_RESET_TOKEN_MINUTES},
        )
        # The raw token is never persisted (only its hash). The API hands it straight to the
        # email task after commit; the outbox event deliberately carries no secret.
        await LedgerService.emit_event(
            db,
            organization_id=user.organization_id,
            event_type="security.password_reset_requested",
            aggregate_type="USER",
            aggregate_id=user.id,
            payload={"user_id": user.id},
        )
        return raw

    @staticmethod
    def _password_token(db: AsyncSession, user: User, valid_for: timedelta) -> str:
        """A single-use link token for setting a password. Only its hash is stored."""
        raw = secrets.token_urlsafe(32)
        db.add(
            PasswordResetToken(
                user_id=user.id, token_hash=_sha256(raw), expires_at=_now() + valid_for
            )
        )
        return raw

    @classmethod
    async def issue_invite(cls, db: AsyncSession, user: User, inviter: User) -> str:
        """
        An invitation is a password-setting link with a longer life: the administrator never
        chooses or sees the new person's password. Returns the raw token for the email task.
        """
        raw = cls._password_token(db, user, timedelta(hours=settings.INVITE_TOKEN_HOURS))
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=inviter.id,
            action="USER_INVITE_SENT",
            entity_type="USER",
            entity_id=user.id,
            old_values=None,
            new_values={"email": user.email, "expires_in_hours": settings.INVITE_TOKEN_HOURS},
        )
        return raw

    @staticmethod
    async def reset_recipient(db: AsyncSession, raw_token: str) -> User | None:
        row = (
            await db.execute(
                select(PasswordResetToken).where(
                    PasswordResetToken.token_hash == _sha256(raw_token)
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        return (await db.execute(select(User).where(User.id == row.user_id))).scalar_one_or_none()

    @staticmethod
    async def password_token_usable(db: AsyncSession, raw_token: str) -> bool:
        """True while a reset/invite link can still set a password (unused, unexpired)."""
        row = (
            await db.execute(
                select(PasswordResetToken).where(
                    PasswordResetToken.token_hash == _sha256(raw_token)
                )
            )
        ).scalar_one_or_none()
        return row is not None and row.used_at is None and row.expires_at > _now()

    @classmethod
    async def reset_password(cls, db: AsyncSession, raw_token: str, new_password: str) -> None:
        row = (
            await db.execute(
                select(PasswordResetToken)
                .where(PasswordResetToken.token_hash == _sha256(raw_token))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.used_at is not None or row.expires_at <= _now():
            raise AuthenticationFailed(
                "Reset token is invalid or expired.", code="INVALID_RESET_TOKEN"
            )

        user = (
            await db.execute(
                select(User).where(User.id == row.user_id).options(selectinload(User.role))
            )
        ).scalar_one()
        await cls._validate_new_password(user, new_password)
        row.used_at = _now()
        user.password_hash = await hash_password_async(new_password)
        user.password_changed_at = _now()
        user.failed_login_attempts = 0
        user.locked_until = None
        await cls.revoke_all_sessions(db, user)
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="PASSWORD_RESET_COMPLETED",
            entity_type="USER",
            entity_id=user.id,
            old_values=None,
            new_values={"sessions_revoked": True},
            event_type="security.password_changed",
        )
