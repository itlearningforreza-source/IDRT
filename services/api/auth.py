"""
IDRC API Authentication
JWT-based authentication with role-based access control
"""
import os
import secrets
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Optional, List

from fastapi import Depends, HTTPException, status, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials, APIKeyHeader
from jose import JWTError, jwt
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import bcrypt

from .database import get_session_dependency, User, APIKey, AuditLog
from .models import Role


# ============================================================
# Configuration
# ============================================================

def _load_secret_key() -> str:
    """Load JWT signing secret.

    In production a strong JWT_SECRET_KEY MUST be provided via the environment.
    A random ephemeral key is generated in development only (tokens do not survive restart).
    """
    key = os.getenv("JWT_SECRET_KEY", "")
    key_file = os.getenv("JWT_SECRET_KEY_FILE")
    if not key and key_file:
        try:
            with open(key_file, encoding="utf-8") as f:
                key = f.read().strip()
        except OSError:
            key = ""
    environment = os.getenv("ENVIRONMENT", "development").lower()
    if key and key != "change-me" and len(key) >= 32:
        return key
    if environment == "production":
        raise RuntimeError(
            "JWT_SECRET_KEY must be set to a strong value (>=32 chars) in production"
        )
    # Development fallback - NOT secure for production; tokens invalidated on restart
    return secrets.token_urlsafe(48)


SECRET_KEY = _load_secret_key()
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))

security = HTTPBearer(auto_error=False)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


# ============================================================
# Token Models
# ============================================================

class TokenData(BaseModel):
    sub: str  # user id
    scopes: List[str] = []
    roles: List[str] = []
    exp: int
    iat: int
    type: str  # "access" or "refresh"
    ver: int = 0  # token version for session revocation


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


# ============================================================
# Password Hashing
# ============================================================

# bcrypt only hashes the first 72 bytes; truncate explicitly to be safe.
def _pw_bytes(password: str) -> bytes:
    return password.encode("utf-8")[:72]


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(_pw_bytes(plain_password), hashed_password.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def get_password_hash(password: str) -> str:
    return bcrypt.hashpw(_pw_bytes(password), bcrypt.gensalt(rounds=12)).decode("utf-8")


# ============================================================
# JWT Functions
# ============================================================

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc).replace(tzinfo=None) + expires_delta
    else:
        expire = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire, "iat": datetime.now(timezone.utc).replace(tzinfo=None), "type": "access"})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def create_refresh_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    to_encode.update({"exp": expire, "iat": datetime.now(timezone.utc).replace(tzinfo=None), "type": "refresh"})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> TokenData:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return TokenData(**payload)
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


# ============================================================
# User Authentication
# ============================================================

async def authenticate_user(
    session: AsyncSession, address: str, password: str
) -> Optional[User]:
    result = await session.execute(select(User).where(User.address == address))
    user = result.scalar_one_or_none()
    if not user:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


async def get_user_by_address(session: AsyncSession, address: str) -> Optional[User]:
    result = await session.execute(select(User).where(User.address == address))
    return result.scalar_one_or_none()


def _coerce_uuid(value):
    import uuid as _uuid
    if isinstance(value, _uuid.UUID):
        return value
    try:
        return _uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


async def get_user_by_id(session: AsyncSession, user_id: str) -> Optional[User]:
    uid = _coerce_uuid(user_id)
    if uid is None:
        return None
    result = await session.execute(select(User).where(User.id == uid))
    return result.scalar_one_or_none()


# ============================================================
# API Key Authentication
# ============================================================

def get_api_key_hash(api_key: str) -> str:
    """Deterministic SHA-256 hash of an API key for secure storage + lookup.

    bcrypt cannot be used here because its random salt makes equality lookups impossible.
    The plaintext key is shown to the user once at creation and never stored.
    """
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


async def verify_api_key(api_key: str, key_hash: str) -> bool:
    return secrets.compare_digest(get_api_key_hash(api_key), key_hash)


async def get_user_from_api_key(
    session: AsyncSession, api_key: str
) -> Optional[User]:
    result = await session.execute(
        select(APIKey).where(APIKey.key_hash == get_api_key_hash(api_key))
    )
    api_key_obj = result.scalar_one_or_none()
    if not api_key_obj or not api_key_obj.is_active:
        return None
    if api_key_obj.expires_at and api_key_obj.expires_at < datetime.now(timezone.utc).replace(tzinfo=None):
        return None
    user = await get_user_by_id(session, str(api_key_obj.user_id))
    if not user or not user.is_active:
        return None
    return user


# ============================================================
# Dependencies
# ============================================================

async def get_current_user_from_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    session: AsyncSession = Depends(get_session_dependency),
) -> User:
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_data = decode_token(credentials.credentials)
    if token_data.type != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await get_user_by_id(session, token_data.sub)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if (user.token_version or 0) != (token_data.ver or 0):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )
    request.state.user_id = str(user.id)
    request.state.user_address = user.address
    return user


async def get_current_user_from_api_key(
    request: Request,
    api_key: str = Depends(api_key_header),
    session: AsyncSession = Depends(get_session_dependency),
) -> User:
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key required",
        )

    user = await get_user_from_api_key(session, api_key)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
        )
    request.state.user_id = str(user.id)
    request.state.user_address = user.address
    return user


async def get_current_user(
    request: Request,
    session: AsyncSession = Depends(get_session_dependency),
) -> User:
    """Try token auth first, then API key. Sets user_id in request.state."""
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.split(" ")[1]
        try:
            token_data = decode_token(token)
            if token_data.type == "access":
                user = await get_user_by_id(session, token_data.sub)
                if (user and user.is_active
                        and (user.token_version or 0) == (token_data.ver or 0)):
                    request.state.user_id = str(user.id)
                    request.state.user_address = user.address
                    return user
        except HTTPException:
            pass

    api_key = request.headers.get("X-API-Key")
    if api_key:
        user = await get_user_from_api_key(session, api_key)
        if user:
            request.state.user_id = str(user.id)
            request.state.user_address = user.address
            return user

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


# ============================================================
# Role-based Access Control
# ============================================================

def require_roles(*required_roles: Role):
    """Dependency factory for role-based access control"""
    async def role_checker(
        current_user: User = Depends(get_current_user),
    ) -> User:
        user_roles = current_user.roles or []
        if isinstance(user_roles, str):
            import json
            user_roles = json.loads(user_roles)

        # Check if user has any of the required roles
        has_role = any(role.value in user_roles for role in required_roles)
        if not has_role and not current_user.is_superuser:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Required role(s): {[r.value for r in required_roles]}"
            )
        return current_user
    return role_checker


def _has_role(user: User, role: Role) -> bool:
    user_roles = user.roles or []
    if isinstance(user_roles, str):
        import json
        try:
            user_roles = json.loads(user_roles)
        except json.JSONDecodeError:
            user_roles = []
    return role.value in user_roles or user.is_superuser


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Require DEFAULT_ADMIN_ROLE or superuser"""
    if not _has_role(current_user, Role.DEFAULT_ADMIN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Required role(s): {[Role.DEFAULT_ADMIN.value]}")
    return current_user


def require_minter(current_user: User = Depends(get_current_user)) -> User:
    """Require MINTER_ROLE"""
    if not _has_role(current_user, Role.MINTER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Required role(s): {[Role.MINTER.value]}")
    return current_user


def require_burner(current_user: User = Depends(get_current_user)) -> User:
    """Require BURNER_ROLE"""
    if not _has_role(current_user, Role.BURNER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Required role(s): {[Role.BURNER.value]}")
    return current_user


def require_pauser(current_user: User = Depends(get_current_user)) -> User:
    """Require PAUSER_ROLE"""
    if not _has_role(current_user, Role.PAUSER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Required role(s): {[Role.PAUSER.value]}")
    return current_user


def require_upgrader(current_user: User = Depends(get_current_user)) -> User:
    """Require UPGRADER_ROLE"""
    if not _has_role(current_user, Role.UPGRADER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Required role(s): {[Role.UPGRADER.value]}")
    return current_user


def require_blacklister(current_user: User = Depends(get_current_user)) -> User:
    """Require BLACKLISTER_ROLE"""
    if not _has_role(current_user, Role.BLACKLISTER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Required role(s): {[Role.BLACKLISTER.value]}")
    return current_user


def require_oracle(current_user: User = Depends(get_current_user)) -> User:
    """Require ORACLE_ROLE"""
    if not _has_role(current_user, Role.ORACLE):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Required role(s): {[Role.ORACLE.value]}")
    return current_user


def require_auditor(current_user: User = Depends(get_current_user)) -> User:
    """Require AUDITOR_ROLE"""
    if not _has_role(current_user, Role.AUDITOR):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Required role(s): {[Role.AUDITOR.value]}")
    return current_user


def require_relayer(current_user: User = Depends(get_current_user)) -> User:
    """Require RELAYER_ROLE"""
    if not _has_role(current_user, Role.RELAYER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Required role(s): {[Role.RELAYER.value]}")
    return current_user


def require_relayer_admin(current_user: User = Depends(get_current_user)) -> User:
    """Require RELAYER_ADMIN_ROLE"""
    if not _has_role(current_user, Role.RELAYER_ADMIN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Required role(s): {[Role.RELAYER_ADMIN.value]}")
    return current_user


# ============================================================
# Audit Logging
# ============================================================

async def log_audit(
    session: AsyncSession,
    user: User,
    action: str,
    resource_type: str,
    resource_id: str = None,
    details: dict = None,
    request: Request = None,
    success: bool = True,
    error_message: str = None,
) -> AuditLog:
    """Log audit event"""
    audit_log = AuditLog(
        user_id=user.id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=str(details) if details else None,
        ip_address=request.client.host if request and request.client else None,
        user_agent=request.headers.get("User-Agent") if request else None,
        success=success,
        error_message=error_message,
    )
    session.add(audit_log)
    await session.flush()
    return audit_log


# ============================================================
# Token Pair Creation
# ============================================================

async def create_token_pair(user: User) -> Token:
    """Create access and refresh token pair"""
    user_roles = user.roles or []
    if isinstance(user_roles, str):
        import json
        user_roles = json.loads(user_roles)

    access_token = create_access_token(
        data={"sub": str(user.id), "roles": user_roles, "scopes": ["read", "write"], "ver": getattr(user, "token_version", 0) or 0}
    )
    refresh_token = create_refresh_token(
        data={"sub": str(user.id), "roles": user_roles, "ver": getattr(user, "token_version", 0) or 0}
    )

    return Token(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=ACCESS_TOKEN_EXPIRE_MINUTES * 60
    )


# ============================================================
# Optional Auth (for public endpoints that can benefit from auth)
# ============================================================

async def get_optional_user(
    request: Request,
    session: AsyncSession = Depends(get_session_dependency),
) -> Optional[User]:
    """Get current user if authenticated, None otherwise"""
    try:
        return await get_current_user(request, session)
    except HTTPException:
        return None


def require_blockchain_address(current_user: User) -> str:
    """Return the authenticated user's on-chain address or raise 400.

    Blockchain callers must be a non-empty checksummable address that holds the
    relevant on-chain role; app-level RBAC alone is not sufficient for `transact`.
    """
    address = getattr(current_user, "address", None)
    if not address or not isinstance(address, str):
        raise HTTPException(status_code=400, detail="Authenticated user has no blockchain address")
    return address
