import hmac
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from jwt import InvalidTokenError
from passlib.context import CryptContext

from app.core.config import settings
from app.core.logging import logger

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )
    
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)

def verify_token(token: str) -> Optional[dict]:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            return None
        return {"username": username}
    except InvalidTokenError:
        return None

def authenticate_user(username: str, password: str) -> bool:
    """
    Authenticate the single admin user.

    1. ADMIN_PASSWORD_HASH (bcrypt) when set. Required outside development (see Settings).
    2. Plain-text ADMIN_PASSWORD only when ENVIRONMENT=development.
    The password is checked even when the username is wrong, and comparisons are
    constant-time, so response timing does not reveal which part was wrong.
    """
    username_ok = hmac.compare_digest(username.encode(), settings.ADMIN_USERNAME.encode())
    hash_value = (settings.ADMIN_PASSWORD_HASH or "").strip()
    if hash_value:
        try:
            password_ok = verify_password(password, hash_value)
        except Exception:
            logger.warning("Hash verification failed")
            return False
    elif settings.is_development and settings.ADMIN_PASSWORD:
        password_ok = hmac.compare_digest(password.encode(), settings.ADMIN_PASSWORD.encode())
    else:
        return False
    return username_ok and password_ok
