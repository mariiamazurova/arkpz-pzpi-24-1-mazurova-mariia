import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from enum import Enum

import bcrypt
import jwt
from dotenv import load_dotenv
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from database import get_db
from models import Device, UserAccount

load_dotenv()

JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "sarkon_dev_secret")
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "120"))

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def hash_password(password: str) -> str:
    """Хешування пароля користувача за допомогою bcrypt."""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Перевірка відповідності відкритого пароля збереженому bcrypt-хешу."""
    return bcrypt.checkpw(
        plain_password.encode("utf-8"),
        password_hash.encode("utf-8"),
    )


def hash_api_key(raw_key: str) -> str:
    """Обчислення SHA-256 хешу API-ключа пристрою для безпечного зберігання."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_device_api_key() -> tuple[str, str]:
    """Генерація нового API-ключа пристрою та його SHA-256 хешу."""
    raw_key = f"srk_{secrets.token_urlsafe(32)}"
    return raw_key, hash_api_key(raw_key)


def create_access_token(user_id: int, role: str) -> str:
    """Створення підписаного JWT-токена доступу з ідентифікатором та роллю користувача."""
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=ACCESS_TOKEN_EXPIRE_MINUTES
    )
    payload = {
        "sub": str(user_id),
        "role": role,
        "exp": expire,
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def extract_role_value(user: UserAccount) -> str:
    """Безпечне вилучення рядкового значення ролі (підтримка Enum і str) у нижньому регістрі."""
    role = getattr(user, "user_role", "")
    if isinstance(role, Enum):
        role = role.value
    return str(role).strip().lower()


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> UserAccount:
    """
    Декодування JWT-токена та завантаження актуального об'єкта користувача з PostgreSQL,
    щоб блокування (is_active=False) або зміна ролі застосовувалися негайно.
    """
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        user_id = int(payload.get("sub"))
    except (jwt.PyJWTError, TypeError, ValueError):
        raise credentials_error

    user = db.get(UserAccount, user_id)
    if not user or not user.is_active:
        raise credentials_error
    return user


def require_roles(*allowed_roles: str):
    """
    Фабрика FastAPI-залежності для контролю доступу на основі ролей (RBAC).
    Повертає 403 Forbidden, якщо обліковий запис неактивний або роль не входить до дозволених.
    """
    normalized_roles = {role.strip().lower() for role in allowed_roles}

    def _role_dependency(
        current_user: UserAccount = Depends(get_current_user),
    ) -> UserAccount:
        if not current_user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is inactive",
            )
        if extract_role_value(current_user) not in normalized_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this operation",
            )
        return current_user

    return _role_dependency


def ensure_owner_or_roles(
    current_user: UserAccount,
    owner_user_id: int,
    *privileged_roles: str,
) -> None:
    """
    Перевірка доступу: дозволяє дію власнику ресурсу або користувачу
    з однією з привілейованих ролей; інакше генерує 403 Forbidden.
    """
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )
    if current_user.user_account_id == owner_user_id:
        return
    allowed = {role.strip().lower() for role in privileged_roles}
    if extract_role_value(current_user) in allowed:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access denied: resource belongs to another user",
    )


def get_current_device(
    x_device_api_key: str = Header(..., alias="X-Device-API-Key"),
    db: Session = Depends(get_db),
) -> Device:
    """Автентифікація IoT-пристрою ESP32 за заголовком X-Device-API-Key."""
    key_hash = hash_api_key(x_device_api_key)
    device = (
        db.query(Device)
        .filter(Device.api_key_hash == key_hash, Device.is_active.is_(True))
        .first()
    )
    if not device:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or inactive device API key",
        )
    return device
