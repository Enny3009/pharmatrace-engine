import hashlib
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import DuplicateRequest
from app.core.permissions import provision_default_roles
from app.core.security import hash_password_async
from app.models.organization import Organization
from app.models.user import Role, RolePermission, User
from app.schemas.auth import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    PasswordTokenCheck,
    PasswordTokenStatus,
    ProfileUpdate,
    RefreshRequest,
    ResetPasswordRequest,
    TenantRegisterRequest,
    TokenResponse,
    UserProfileRead,
)
from app.services.auth_service import AuthService
from app.services.ledger_service import LedgerService

router = APIRouter(prefix="/auth", tags=["Authentication & Tenant Provisioning"])


def _client(request: Request) -> tuple[str | None, str | None]:
    return request.headers.get("user-agent"), request.client.host if request.client else None


def _tokens(access: str, refresh: str) -> TokenResponse:
    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


async def _profile(db: AsyncSession, user_id: uuid.UUID) -> UserProfileRead:
    user = (
        await db.execute(
            select(User)
            .where(User.id == user_id)
            .options(
                selectinload(User.role)
                .selectinload(Role.role_permissions)
                .selectinload(RolePermission.permission),
                selectinload(User.organization),
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    user.permissions = frozenset(rp.permission.name for rp in user.role.role_permissions)
    return UserProfileRead.from_user(user)


@router.post(
    "/register",
    response_model=UserProfileRead,
    status_code=status.HTTP_201_CREATED,
    summary="Onboard an organization (tenant) with its owner account and default roles",
)
async def register_tenant(
    payload: TenantRegisterRequest, db: AsyncSession = Depends(get_db)
) -> UserProfileRead:
    exists = (
        await db.execute(
            select(Organization.id).where(Organization.license_number == payload.license_number)
        )
    ).scalar_one_or_none()
    if exists is not None:
        raise DuplicateRequest(
            "An organization with this regulatory license number is already registered.",
            code="ORGANIZATION_EXISTS",
        )
    if await AuthService.email_in_use(db, payload.admin_email):
        raise DuplicateRequest(
            "An account with this email address already exists. "
            "Sign in or reset your password instead.",
            code="EMAIL_TAKEN",
        )

    genesis_seed = f"{payload.license_number}:{payload.legal_name}:{datetime.now(UTC).isoformat()}:{uuid.uuid4()}"
    org = Organization(
        name=payload.organization_name,
        legal_name=payload.legal_name,
        license_number=payload.license_number,
        genesis_hash=hashlib.sha256(genesis_seed.encode()).hexdigest(),
        status="ACTIVE",
    )
    db.add(org)
    await db.flush()

    roles = await provision_default_roles(db, org.id)
    owner = User(
        organization_id=org.id,
        role_id=roles["OWNER"].id,
        email=payload.admin_email.lower().strip(),
        password_hash=await hash_password_async(payload.admin_password),
        first_name=payload.admin_first_name,
        last_name=payload.admin_last_name,
        is_active=True,
    )
    db.add(owner)
    await db.flush()

    await LedgerService.record(
        db,
        organization_id=org.id,
        user_id=owner.id,
        action="ORGANIZATION_REGISTERED",
        entity_type="ORGANIZATION",
        entity_id=org.id,
        old_values=None,
        new_values={
            "name": org.name,
            "license_number": org.license_number,
            "owner_email": owner.email,
            "roles_provisioned": sorted(roles),
        },
        event_type="organization.registered",
    )
    await db.commit()
    return await _profile(db, owner.id)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Sign in (lockout after repeated failures, §11.300)",
)
async def login(
    payload: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> TokenResponse:
    user = await AuthService.authenticate(
        db, email=payload.email, password=payload.password, organization_id=payload.organization_id
    )
    ua, ip = _client(request)
    access, refresh, _ = await AuthService.issue_tokens(db, user, user_agent=ua, ip_address=ip)
    await db.commit()
    return _tokens(access, refresh)


@router.post(
    "/refresh", response_model=TokenResponse, summary="Rotate refresh token (reuse detection)"
)
async def refresh(
    payload: RefreshRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> TokenResponse:
    ua, ip = _client(request)
    access, new_refresh, _ = await AuthService.rotate_refresh_token(
        db, payload.refresh_token, user_agent=ua, ip_address=ip
    )
    await db.commit()
    return _tokens(access, new_refresh)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Revoke this session")
async def logout(payload: RefreshRequest, db: AsyncSession = Depends(get_db)) -> Response:
    await AuthService.logout(db, payload.refresh_token)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/logout-all",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke every session of the current user (all devices)",
)
async def logout_all(
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)
) -> Response:
    await AuthService.revoke_all_sessions(db, current_user)
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="ALL_SESSIONS_REVOKED",
        entity_type="USER",
        entity_id=current_user.id,
        old_values=None,
        new_values={"initiated_by": "self"},
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/me",
    response_model=UserProfileRead,
    summary="Current identity, tenant and effective permissions",
)
async def get_me(current_user: User = Depends(get_current_user)) -> UserProfileRead:
    return UserProfileRead.from_user(current_user)


@router.patch("/me", response_model=UserProfileRead, summary="Update own profile")
async def update_me(
    payload: ProfileUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> UserProfileRead:
    changes = payload.model_dump(exclude_unset=True)
    old = {k: getattr(current_user, k) for k in changes}
    for key, value in changes.items():
        setattr(current_user, key, value)
    if changes:
        await LedgerService.record(
            db,
            organization_id=current_user.organization_id,
            user_id=current_user.id,
            action="PROFILE_UPDATED",
            entity_type="USER",
            entity_id=current_user.id,
            old_values=old,
            new_values=changes,
        )
    await db.commit()
    return await _profile(db, current_user.id)


@router.post(
    "/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change password (revokes all sessions)",
)
async def change_password(
    payload: ChangePasswordRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    await AuthService.change_password(
        db, current_user, payload.current_password, payload.new_password
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/forgot-password",
    response_model=ForgotPasswordResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request a password-reset email (identical response whether or not the account exists)",
)
async def forgot_password(
    payload: ForgotPasswordRequest, db: AsyncSession = Depends(get_db)
) -> ForgotPasswordResponse:
    raw = await AuthService.request_password_reset(db, payload.email, payload.organization_id)
    await db.commit()
    if raw is not None:
        try:
            from app.workers.notification_tasks import send_password_reset_email

            send_password_reset_email.apply_async(
                args=[raw], queue="q.pharma.notifications", retry=False
            )
        except Exception:  # noqa: BLE001 - user can simply request again; never leak the failure
            pass
    expose = settings.EXPOSE_DEBUG_TOKENS and settings.ENVIRONMENT == "development"
    return ForgotPasswordResponse(
        message="If an account exists for this email, a reset link has been sent.",
        debug_reset_token=raw if expose else None,
    )


@router.post(
    "/reset-password/check",
    response_model=PasswordTokenStatus,
    summary="Is a reset or invitation link still usable? (checked when the page opens)",
)
async def check_reset_token(
    payload: PasswordTokenCheck, db: AsyncSession = Depends(get_db)
) -> PasswordTokenStatus:
    return PasswordTokenStatus(usable=await AuthService.password_token_usable(db, payload.token))


@router.post(
    "/reset-password", status_code=status.HTTP_204_NO_CONTENT, summary="Complete password reset"
)
async def reset_password(
    payload: ResetPasswordRequest, db: AsyncSession = Depends(get_db)
) -> Response:
    await AuthService.reset_password(db, payload.token, payload.new_password)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
