import hmac
import logging
import os
import secrets
from datetime import UTC, datetime, timedelta
from typing import Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jwt.exceptions import PyJWTError
from pydantic import BaseModel

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30
_EPHEMERAL_FALLBACK_KEY = secrets.token_urlsafe(48)


def _get_jwt_secret() -> str:
    configured = os.getenv("SUPEREGO_JWT_SECRET", "").strip()
    if configured and configured != "YOUR_SECRET_KEY" and len(configured) >= 32:
        return configured
    if configured:
        logging.warning(
            "SUPEREGO_JWT_SECRET is weak or uses a placeholder; using ephemeral process secret."
        )
    return _EPHEMERAL_FALLBACK_KEY


class Token(BaseModel):
    access_token: str
    token_type: str
    role: str


class TokenData(BaseModel):
    username: Optional[str] = None
    role: Optional[str] = None


class User(BaseModel):
    username: str
    email: Optional[str] = None
    role: str = "user"


router = APIRouter(tags=["auth"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/token")
optional_oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/auth/token", auto_error=False
)


def _decode_user_token(token: str) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, _get_jwt_secret(), algorithms=[ALGORITHM])
        username: Optional[str] = payload.get("sub")
        role: str = payload.get("role", "user")
        if not username:
            raise credentials_exception
        token_data = TokenData(username=username, role=role)
    except PyJWTError as exc:
        raise credentials_exception from exc
    return User(username=str(token_data.username), role=str(token_data.role or "user"))


async def get_current_user(token: str = Depends(oauth2_scheme)) -> User:
    return _decode_user_token(token)


async def get_optional_current_user(
    token: Optional[str] = Depends(optional_oauth2_scheme),
) -> Optional[User]:
    if not token:
        return None
    return _decode_user_token(token)


async def get_admin_user(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions",
        )
    return current_user


def create_access_token(
    data: dict, expires_delta: Optional[timedelta] = None
) -> str:
    to_encode = data.copy()
    expire = datetime.now(UTC) + (expires_delta or timedelta(minutes=15))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, _get_jwt_secret(), algorithm=ALGORITHM)


async def _authenticate_admin(form_data: OAuth2PasswordRequestForm) -> Token:
    expected_user = os.getenv("SUPEREGO_ADMIN_USERNAME", "").strip()
    expected_password = os.getenv("SUPEREGO_ADMIN_PASSWORD", "")
    if not expected_user or not expected_password:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin authentication is not configured on this server.",
        )

    user_ok = hmac.compare_digest(
        form_data.username.encode("utf-8"), expected_user.encode("utf-8")
    )
    pass_ok = hmac.compare_digest(
        form_data.password.encode("utf-8"), expected_password.encode("utf-8")
    )
    if not (user_ok and pass_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(
        data={"sub": expected_user, "role": "admin"},
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    )
    return Token(access_token=access_token, token_type="bearer", role="admin")


@router.post("/api/auth/token", response_model=Token)
async def login_for_access_token(
    form_data: OAuth2PasswordRequestForm = Depends(),
) -> Token:
    return await _authenticate_admin(form_data)


@router.post("/token", response_model=Token, include_in_schema=False)
async def login_for_access_token_legacy(
    form_data: OAuth2PasswordRequestForm = Depends(),
) -> Token:
    return await _authenticate_admin(form_data)
