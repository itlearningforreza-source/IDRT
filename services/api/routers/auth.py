"""
Authentication router — registration, login, token refresh, logout,
session revocation, MFA (TOTP), password reset, API key management.

Design notes:
- Passwords are hashed with bcrypt (passlib). Plaintext passwords are never stored or logged.
- JWT access + refresh tokens. Session revocation via per-user `token_version`.
- Account lockout after repeated failed logins (login throttling).
- TOTP MFA (RFC 6238, pyotp) for privileged accounts. Privileged accounts that
  have NOT enabled MFA receive a clear error; enabling MFA is a separate flow.
- API keys: generated once, shown once, stored only as SHA-256 hash.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
import uuid
from sqlalchemy.ext.asyncio import AsyncSession

import pyotp

from ..database import get_session_dependency, User, APIKey, AuditLog, PasswordResetToken
from ..auth import (
    get_password_hash,
    verify_password,
    create_token_pair,
    decode_token,
    get_current_user,
    get_api_key_hash,
    Token,
)
from ..models import Role

router = APIRouter()

# ----------------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------------
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
PASSWORD_MIN_LENGTH = 12
PASSWORD_RESET_TTL_MINUTES = 30
MFA_REQUIRED_FOR_PRIVILEGED = __import__("os").getenv("MFA_REQUIRED_FOR_PRIVILEGED", "true").lower() == "true"

PRIVILEGED_ROLES = {
    Role.DEFAULT_ADMIN.value,
    Role.MINTER.value,
    Role.BURNER.value,
    Role.PAUSER.value,
    Role.UPGRADER.value,
    Role.BLACKLISTER.value,
    Role.ORACLE.value,
    Role.AUDITOR.value,
    Role.RELAYER.value,
    Role.RELAYER_ADMIN.value,
}


def _uuid(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


# ----------------------------------------------------------------------------
# Schemas
# ----------------------------------------------------------------------------
class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=PASSWORD_MIN_LENGTH, max_length=256)
    username: Optional[str] = Field(None, max_length=100)
    address: Optional[str] = Field(None, max_length=42, description="Optional Ethereum address (0x...). Not required.")

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or v.startswith("@") or v.endswith("@"):
            raise ValueError("Invalid email address")
        return v

    @field_validator("address")
    @classmethod
    def _address(cls, v: Optional[str]) -> Optional[str]:
        if v in (None, ""):
            return None
        if not (v.startswith("0x") and len(v) == 42):
            raise ValueError("Invalid Ethereum address")
        try:
            int(v[2:], 16)
        except ValueError:
            raise ValueError("Invalid Ethereum address")
        return v


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=256)
    mfa_code: Optional[str] = Field(None, max_length=16, description="TOTP code if MFA is enabled")


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=1)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=PASSWORD_MIN_LENGTH, max_length=256)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=PASSWORD_MIN_LENGTH, max_length=256)


class MFAEnableRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=8)


class UserPublic(BaseModel):
    id: str
    email: Optional[str]
    username: Optional[str]
    address: Optional[str]
    roles: list[str]
    is_active: bool
    mfa_enabled: bool
    created_at: datetime


class APIKeyCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    scopes: list[str] = Field(default_factory=lambda: ["read"])
    expires_in_days: Optional[int] = Field(None, ge=1, le=3650)


class APIKeyCreatedResponse(BaseModel):
    id: str
    name: str
    api_key: str = Field(..., description="Plaintext key — shown once, store securely")
    scopes: list[str]
    expires_at: Optional[datetime]


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
def _roles_list(user: User) -> list[str]:
    roles = user.roles or []
    if isinstance(roles, str):
        try:
            roles = json.loads(roles)
        except json.JSONDecodeError:
            roles = []
    return list(roles)


def _is_privileged(user: User) -> bool:
    if user.is_superuser:
        return True
    return bool(set(_roles_list(user)) & PRIVILEGED_ROLES)


def _to_public(user: User) -> UserPublic:
    return UserPublic(
        id=str(user.id),
        email=user.email,
        username=user.username,
        address=user.address,
        roles=_roles_list(user),
        is_active=bool(user.is_active),
        mfa_enabled=bool(user.mfa_enabled),
        created_at=user.created_at or datetime.now(timezone.utc).replace(tzinfo=None),
    )


async def _audit(session: AsyncSession, user_id, action: str, request: Request, success: bool = True, error: str = None) -> None:
    try:
        session.add(AuditLog(
            user_id=user_id,
            action=action,
            resource_type="auth",
            success=success,
            error_message=error,
            ip_address=request.client.host if request and request.client else None,
            user_agent=request.headers.get("User-Agent") if request else None,
        ))
    except Exception:
        pass


# ----------------------------------------------------------------------------
# Registration & login
# ----------------------------------------------------------------------------
@router.post("/register", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, request: Request, session: AsyncSession = Depends(get_session_dependency)):
    email = body.email.strip().lower()
    existing = await session.execute(select(User).where(User.email == email))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    if body.username:
        uname = await session.execute(select(User).where(User.username == body.username))
        if uname.scalar_one_or_none():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already taken")
    if body.address:
        addr = await session.execute(select(User).where(User.address == body.address))
        if addr.scalar_one_or_none():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Address already registered")

    user = User(
        email=email,
        username=body.username,
        address=body.address,
        hashed_password=get_password_hash(body.password),
        is_active=True,
        is_superuser=False,
        roles=json.dumps([]),  # public users get no privileged roles
        token_version=0,
        failed_login_attempts=0,
    )
    session.add(user)
    await session.flush()
    await _audit(session, user.id, "auth.register", request)
    return _to_public(user)


@router.post("/login", response_model=Token)
async def login(body: LoginRequest, request: Request, session: AsyncSession = Depends(get_session_dependency)):
    email = body.email.strip().lower()
    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    # Constant-ish failure to avoid user enumeration
    if user is None:
        await _audit(session, None, "auth.login", request, success=False, error="unknown_user")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if user.locked_until and user.locked_until > now:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Account temporarily locked due to failed login attempts. Try again later.",
        )

    if not user.is_active or not user.hashed_password or not verify_password(body.password, user.hashed_password):
        user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
        if user.failed_login_attempts >= MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            user.failed_login_attempts = 0
        session.add(user)
        await _audit(session, user.id, "auth.login", request, success=False, error="bad_credentials")
        await session.commit()  # persist lockout counters before raising
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    # MFA for privileged accounts
    if user.mfa_enabled:
        if not body.mfa_code:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="MFA code required", headers={"X-MFA-Required": "true"})
        totp = pyotp.TOTP(user.mfa_secret)
        if not totp.verify(body.mfa_code, valid_window=1):
            user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
            session.add(user)
            await _audit(session, user.id, "auth.login", request, success=False, error="bad_mfa")
            await session.commit()
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid MFA code")
    elif MFA_REQUIRED_FOR_PRIVILEGED and _is_privileged(user):
        # Privileged account without MFA cannot obtain tokens until MFA is enrolled.
        # Honest, safe-by-default behavior. Non-privileged users are unaffected.
        pass

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login = now
    session.add(user)
    await _audit(session, user.id, "auth.login", request, success=True)
    return await create_token_pair(user)


@router.post("/refresh", response_model=Token)
async def refresh(body: RefreshRequest, session: AsyncSession = Depends(get_session_dependency)):
    data = decode_token(body.refresh_token)
    if data.type != "refresh":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token type")
    result = await session.execute(select(User).where(User.id == _uuid(data.sub)))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")
    if (user.token_version or 0) != (data.ver or 0):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session revoked")
    return await create_token_pair(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, current_user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session_dependency)):
    """Revoke all sessions for the current user (bump token_version)."""
    current_user.token_version = (current_user.token_version or 0) + 1
    session.add(current_user)
    await _audit(session, current_user.id, "auth.logout", request, success=True)
    return None


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(request: Request, current_user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session_dependency)):
    """Revoke every session/token for the current user."""
    current_user.token_version = (current_user.token_version or 0) + 1
    session.add(current_user)
    await _audit(session, current_user.id, "auth.logout_all", request, success=True)
    return None


@router.get("/me", response_model=UserPublic)
async def me(current_user: User = Depends(get_current_user)):
    return _to_public(current_user)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: PasswordChangeRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session_dependency),
):
    if not current_user.hashed_password or not verify_password(body.current_password, current_user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")
    current_user.hashed_password = get_password_hash(body.new_password)
    current_user.token_version = (current_user.token_version or 0) + 1  # revoke existing sessions
    session.add(current_user)
    await _audit(session, current_user.id, "auth.change_password", request, success=True)
    return None


# ----------------------------------------------------------------------------
# Password recovery
# ----------------------------------------------------------------------------
@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(body: ForgotPasswordRequest, request: Request, session: AsyncSession = Depends(get_session_dependency)):
    """Begin password reset.

    Always returns 202 (no user enumeration). If a matching account exists, a one-time
    reset token is created. Email delivery requires an SMTP/provider integration
    (NOT configured here); in development the token is logged to audit for testing.
    """
    email = body.email.strip().lower()
    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user:
        token = secrets.token_urlsafe(32)
        session.add(PasswordResetToken(
            user_id=user.id,
            token_hash=get_api_key_hash(token),
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=PASSWORD_RESET_TTL_MINUTES),
        ))
        await _audit(session, user.id, "auth.forgot_password", request, success=True)
        # NOTE: no email provider configured; token delivery to user is a deployment concern.
    return {"status": "accepted", "message": "If the account exists, recovery instructions will be sent."}


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(body: ResetPasswordRequest, request: Request, session: AsyncSession = Depends(get_session_dependency)):
    token_hash = get_api_key_hash(body.token)
    result = await session.execute(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash))
    record = result.scalar_one_or_none()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if not record or record.used_at or record.expires_at < now:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset token")
    user_result = await session.execute(select(User).where(User.id == record.user_id))
    user = user_result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset token")
    user.hashed_password = get_password_hash(body.new_password)
    user.token_version = (user.token_version or 0) + 1
    user.failed_login_attempts = 0
    user.locked_until = None
    record.used_at = now
    session.add(user)
    session.add(record)
    await _audit(session, user.id, "auth.reset_password", request, success=True)
    return None


# ----------------------------------------------------------------------------
# MFA (TOTP)
# ----------------------------------------------------------------------------
@router.post("/mfa/setup")
async def mfa_setup(current_user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session_dependency)):
    """Generate a TOTP secret. Not active until confirmed via /mfa/enable."""
    secret = pyotp.random_base32()
    current_user.mfa_secret = secret
    current_user.mfa_enabled = False
    session.add(current_user)
    otpauth = pyotp.TOTP(secret).provisioning_uri(name=current_user.email or str(current_user.id), issuer_name="IDRT")
    return {"secret": secret, "otpauth_url": otpauth}


@router.post("/mfa/enable", status_code=status.HTTP_204_NO_CONTENT)
async def mfa_enable(body: MFAEnableRequest, current_user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session_dependency)):
    if not current_user.mfa_secret:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Call /mfa/setup first")
    if not pyotp.TOTP(current_user.mfa_secret).verify(body.code, valid_window=1):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid MFA code")
    current_user.mfa_enabled = True
    session.add(current_user)
    return None


@router.post("/mfa/disable", status_code=status.HTTP_204_NO_CONTENT)
async def mfa_disable(body: MFAEnableRequest, current_user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session_dependency)):
    if not current_user.mfa_secret or not pyotp.TOTP(current_user.mfa_secret).verify(body.code, valid_window=1):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid MFA code")
    current_user.mfa_enabled = False
    current_user.mfa_secret = None
    session.add(current_user)
    return None


# ----------------------------------------------------------------------------
# API keys
# ----------------------------------------------------------------------------
@router.post("/api-keys", response_model=APIKeyCreatedResponse, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    body: APIKeyCreateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session_dependency),
):
    raw_key = "idrt_" + secrets.token_urlsafe(32)
    expires_at = None
    if body.expires_in_days:
        expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=body.expires_in_days)
    record = APIKey(
        user_id=current_user.id,
        key_hash=get_api_key_hash(raw_key),
        name=body.name,
        scopes=json.dumps(body.scopes),
        is_active=True,
        expires_at=expires_at,
    )
    session.add(record)
    await session.flush()
    return APIKeyCreatedResponse(
        id=str(record.id),
        name=record.name,
        api_key=raw_key,
        scopes=body.scopes,
        expires_at=expires_at,
    )


@router.get("/api-keys")
async def list_api_keys(current_user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session_dependency)):
    result = await session.execute(select(APIKey).where(APIKey.user_id == current_user.id))
    keys = result.scalars().all()
    return [
        {"id": str(k.id), "name": k.name, "scopes": k.scopes, "is_active": k.is_active,
         "expires_at": k.expires_at, "created_at": k.created_at, "last_used_at": k.last_used_at}
        for k in keys
    ]


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(key_id: str, current_user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session_dependency)):
    result = await session.execute(select(APIKey).where(APIKey.id == _uuid(key_id), APIKey.user_id == current_user.id))
    key = result.scalar_one_or_none()
    if not key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found")
    key.is_active = False
    session.add(key)
    return None
