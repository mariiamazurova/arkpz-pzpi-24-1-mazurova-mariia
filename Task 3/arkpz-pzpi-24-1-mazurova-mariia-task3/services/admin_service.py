import hashlib
import ipaddress
import json
import os
import tempfile
import threading
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from dotenv import load_dotenv
from sqlalchemy import Date, DateTime, inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import models

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
STORAGE_DIR = BASE_DIR / "storage"
CERTS_DIR = BASE_DIR / "certs"
_raw_backup_dir = os.getenv("SYSTEM_BACKUP_DIR", "backups")
BACKUP_DIR = (
    Path(_raw_backup_dir)
    if Path(_raw_backup_dir).is_absolute()
    else BASE_DIR / _raw_backup_dir
)

AUDIT_LOG_PATH = STORAGE_DIR / "audit.jsonl"
SETTINGS_PATH = STORAGE_DIR / "system_settings.json"
SERVER_CERT_PATH = CERTS_DIR / "server.crt"
SERVER_KEY_PATH = CERTS_DIR / "server.key"

_AUDIT_LOCK = threading.Lock()
_SETTINGS_LOCK = threading.Lock()

_SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "token",
    "access_token",
    "api_key",
    "api_key_hash",
    "private_key",
    "secret",
}

DEFAULT_SETTINGS: list[dict[str, Any]] = [
    {
        "setting_key": "default_locale",
        "setting_value": "uk-UA",
        "value_type": "string",
        "description_uk": "Локаль системи за замовчуванням (uk-UA або en-US)",
        "description_en": "Default system locale (uk-UA or en-US)",
        "updated_by_id": None,
        "updated_at_utc": None,
    },
    {
        "setting_key": "backup_retention_count",
        "setting_value": 10,
        "value_type": "int",
        "description_uk": "Максимальна кількість резервних копій, що зберігаються",
        "description_en": "Maximum number of retained backup snapshots",
        "updated_by_id": None,
        "updated_at_utc": None,
    },
    {
        "setting_key": "gemini_enabled",
        "setting_value": True,
        "value_type": "bool",
        "description_uk": "Увімкнення генерації пояснень через Google Gemini API",
        "description_en": "Enable workout explanation generation via Google Gemini API",
        "updated_by_id": None,
        "updated_at_utc": None,
    },
    {
        "setting_key": "max_imu_batch_size",
        "setting_value": 5000,
        "value_type": "int",
        "description_uk": "Максимальний розмір пакету IMU-замірів за один запит",
        "description_en": "Maximum IMU sample batch size per request",
        "updated_by_id": None,
        "updated_at_utc": None,
    },
    {
        "setting_key": "maintenance_mode",
        "setting_value": False,
        "value_type": "bool",
        "description_uk": "Режим технічного обслуговування сервера",
        "description_en": "Server maintenance mode flag",
        "updated_by_id": None,
        "updated_at_utc": None,
    },
]

# Порядок 8 таблиць з урахуванням зовнішніх ключів (FK)
TABLE_MODELS = [
    models.UserAccount,
    models.Device,
    models.Exercise,
    models.TrainingPlan,
    models.Workout,
    models.ExerciseSet,
    models.ImuSample,
    models.LlmExplanation,
]


class AdminValidationError(ValueError):
    """Помилка валідації бізнес-правил адміністрування (400 Bad Request)."""


class AdminNotFoundError(LookupError):
    """Помилка відсутності ресурсу в адміністративному сервісі (404 Not Found)."""


def _atomic_write_text(target_path: Path, content: str) -> None:
    """Атомарний запис тексту у файл через тимчасовий файл та os.replace."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(target_path.parent),
        prefix=f".{target_path.name}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            tmp_file.write(content)
        os.replace(tmp_name, target_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.remove(tmp_name)
        raise


def _atomic_write_bytes(target_path: Path, content: bytes) -> None:
    """Атомарний запис байтів у файл через тимчасовий файл та os.replace."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(target_path.parent),
        prefix=f".{target_path.name}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "wb") as tmp_file:
            tmp_file.write(content)
        os.replace(tmp_name, target_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.remove(tmp_name)
        raise


def ensure_runtime_directories_and_settings() -> None:
    """Ініціалізує директорії storage/, backups/, certs/ та дефолтні системні налаштування."""
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    CERTS_DIR.mkdir(parents=True, exist_ok=True)

    with _SETTINGS_LOCK:
        if not SETTINGS_PATH.exists():
            now_iso = datetime.now(timezone.utc).isoformat()
            initial = []
            for item in DEFAULT_SETTINGS:
                copy_item = dict(item)
                copy_item["updated_at_utc"] = now_iso
                initial.append(copy_item)
            _atomic_write_text(
                SETTINGS_PATH,
                json.dumps(initial, ensure_ascii=False, indent=2),
            )


def _sanitize_details(data: Any) -> Any:
    """Рекурсивно очищує деталі аудиту від чутливих полів (паролів, токенів, ключів)."""
    if isinstance(data, dict):
        cleaned = {}
        for k, v in data.items():
            if str(k).lower() in _SENSITIVE_KEYS:
                continue
            cleaned[k] = _sanitize_details(v)
        return cleaned
    if isinstance(data, list):
        return [_sanitize_details(item) for item in data]
    return data


def write_audit_event(
    action: str,
    entity_type: str,
    entity_id: Optional[str | int] = None,
    actor_user_id: Optional[int] = None,
    details: Optional[dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> None:
    """Потокобезпечний append-only запис події аудиту у storage/audit.jsonl."""
    ensure_runtime_directories_and_settings()
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "actor_user_id": actor_user_id,
        "action": action,
        "entity_type": entity_type,
        "entity_id": str(entity_id) if entity_id is not None else None,
        "details": _sanitize_details(details or {}),
        "ip_address": ip_address,
    }
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with _AUDIT_LOCK:
        with open(AUDIT_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)


def read_audit_events(
    skip: int = 0,
    limit: int = 50,
    actor_user_id: Optional[int] = None,
    action: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
) -> dict[str, Any]:
    """Читає події з storage/audit.jsonl з фільтрацією та пагінацією (новіші спочатку)."""
    ensure_runtime_directories_and_settings()
    if not AUDIT_LOG_PATH.exists():
        return {"total": 0, "items": []}

    events: list[dict[str, Any]] = []
    with _AUDIT_LOCK:
        with open(AUDIT_LOG_PATH, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                events.append(item)

    events.reverse()

    filtered: list[dict[str, Any]] = []
    for ev in events:
        if actor_user_id is not None and ev.get("actor_user_id") != actor_user_id:
            continue
        if action and ev.get("action") != action:
            continue
        if date_from or date_to:
            try:
                ev_dt = datetime.fromisoformat(ev["timestamp"])
                if ev_dt.tzinfo is None:
                    ev_dt = ev_dt.replace(tzinfo=timezone.utc)
            except (KeyError, ValueError, TypeError):
                continue
            if date_from:
                df = date_from if date_from.tzinfo else date_from.replace(tzinfo=timezone.utc)
                if ev_dt < df:
                    continue
            if date_to:
                dt = date_to if date_to.tzinfo else date_to.replace(tzinfo=timezone.utc)
                if ev_dt > dt:
                    continue
        filtered.append(ev)

    total = len(filtered)
    return {"total": total, "items": filtered[skip : skip + limit]}


# ==================== Системні налаштування ====================
def get_all_settings() -> list[dict[str, Any]]:
    """Повертає всі системні налаштування з storage/system_settings.json."""
    ensure_runtime_directories_and_settings()
    with _SETTINGS_LOCK:
        raw = SETTINGS_PATH.read_text(encoding="utf-8")
        return json.loads(raw)


def get_setting_value(setting_key: str, default: Any = None) -> Any:
    """Отримує поточне значення конкретного системного налаштування."""
    for item in get_all_settings():
        if item.get("setting_key") == setting_key:
            return item.get("setting_value", default)
    return default


def _validate_setting_type(value: Any, value_type: str) -> Any:
    """Сувора перевірка відповідності нового значення заявленому типу."""
    if value_type == "bool":
        if not isinstance(value, bool):
            raise AdminValidationError("Очікується булеве значення (bool).")
        return value
    if value_type == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise AdminValidationError("Очікується цілочисельне значення (int).")
        return value
    if value_type == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise AdminValidationError("Очікується числове значення (float).")
        return float(value)
    if value_type == "string":
        if not isinstance(value, str):
            raise AdminValidationError("Очікується рядкове значення (string).")
        return value
    raise AdminValidationError(f"Невідомий тип налаштування: {value_type}")


def update_setting(
    setting_key: str,
    new_value: Any,
    actor_user_id: int,
    ip_address: Optional[str] = None,
) -> dict[str, Any]:
    """Валідує, атомарно оновлює системне налаштування та логує подію в audit.jsonl."""
    ensure_runtime_directories_and_settings()
    with _SETTINGS_LOCK:
        settings_list = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        target = next(
            (s for s in settings_list if s.get("setting_key") == setting_key),
            None,
        )
        if target is None:
            raise AdminNotFoundError(f"Налаштування '{setting_key}' не знайдено.")

        validated_val = _validate_setting_type(new_value, target["value_type"])
        old_val = target.get("setting_value")
        target["setting_value"] = validated_val
        target["updated_by_id"] = actor_user_id
        target["updated_at_utc"] = datetime.now(timezone.utc).isoformat()

        _atomic_write_text(
            SETTINGS_PATH,
            json.dumps(settings_list, ensure_ascii=False, indent=2),
        )

    write_audit_event(
        action="SETTING_UPDATED",
        entity_type="system_setting",
        entity_id=setting_key,
        actor_user_id=actor_user_id,
        details={"old_value": old_val, "new_value": validated_val},
        ip_address=ip_address,
    )
    return target


# ==================== Управління користувачами ====================
def list_users_filtered(
    db: Session,
    skip: int = 0,
    limit: int = 50,
    user_role: Optional[str] = None,
    is_active: Optional[bool] = None,
) -> list[models.UserAccount]:
    """Повертає список користувачів з фільтрацією за роллю та статусом активності."""
    query = db.query(models.UserAccount)
    if user_role is not None:
        query = query.filter(models.UserAccount.user_role == user_role)
    if is_active is not None:
        query = query.filter(models.UserAccount.is_active.is_(is_active))
    return (
        query.order_by(models.UserAccount.user_account_id.asc())
        .offset(skip)
        .limit(limit)
        .all()
    )


def update_user_status(
    db: Session,
    target_user_id: int,
    is_active: bool,
    actor_user: models.UserAccount,
    ip_address: Optional[str] = None,
) -> models.UserAccount:
    """Змінює статус активності користувача із забороною самоблокування."""
    user = db.get(models.UserAccount, target_user_id)
    if not user:
        raise AdminNotFoundError("Користувача не знайдено.")
    if target_user_id == actor_user.user_account_id and not is_active:
        raise AdminValidationError("Адміністратор не може заблокувати власний обліковий запис.")

    old_status = user.is_active
    user.is_active = is_active
    db.commit()
    db.refresh(user)

    write_audit_event(
        action="USER_STATUS_UPDATED",
        entity_type="user_account",
        entity_id=target_user_id,
        actor_user_id=actor_user.user_account_id,
        details={"old_is_active": old_status, "new_is_active": is_active},
        ip_address=ip_address,
    )
    return user


def update_user_role(
    db: Session,
    target_user_id: int,
    new_role: str,
    actor_user: models.UserAccount,
    ip_address: Optional[str] = None,
) -> models.UserAccount:
    """Змінює роль користувача із захистом єдиного активного адміністратора."""
    user = db.get(models.UserAccount, target_user_id)
    if not user:
        raise AdminNotFoundError("Користувача не знайдено.")

    if user.user_role == "admin" and new_role != "admin" and user.is_active:
        active_admins_count = (
            db.query(models.UserAccount)
            .filter(
                models.UserAccount.user_role == "admin",
                models.UserAccount.is_active.is_(True),
            )
            .count()
        )
        if active_admins_count <= 1:
            raise AdminValidationError(
                "Неможливо понизити роль єдиного активного адміністратора системи."
            )

    old_role = user.user_role
    user.user_role = new_role
    db.commit()
    db.refresh(user)

    write_audit_event(
        action="ROLE_CHANGED",
        entity_type="user_account",
        entity_id=target_user_id,
        actor_user_id=actor_user.user_account_id,
        details={"old_role": old_role, "new_role": new_role},
        ip_address=ip_address,
    )
    return user


def delete_user_admin(
    db: Session,
    target_user_id: int,
    actor_user: models.UserAccount,
    ip_address: Optional[str] = None,
) -> None:
    """Видаляє користувача адміністратором (крім самого себе)."""
    if target_user_id == actor_user.user_account_id:
        raise AdminValidationError("Адміністратор не може видалити власний обліковий запис цим методом.")
    user = db.get(models.UserAccount, target_user_id)
    if not user:
        raise AdminNotFoundError("Користувача не знайдено.")

    if user.user_role == "admin" and user.is_active:
        active_admins_count = (
            db.query(models.UserAccount)
            .filter(
                models.UserAccount.user_role == "admin",
                models.UserAccount.is_active.is_(True),
            )
            .count()
        )
        if active_admins_count <= 1:
            raise AdminValidationError("Неможливо видалити єдиного активного адміністратора.")

    _cascade_delete_user_records(db, user)
    write_audit_event(
        action="USER_DELETED",
        entity_type="user_account",
        entity_id=target_user_id,
        actor_user_id=actor_user.user_account_id,
        details={"deleted_user_id": target_user_id},
        ip_address=ip_address,
    )


# ==================== Резервне копіювання, відновлення, експорт/імпорт ====================
def _serialize_value(val: Any) -> Any:
    """Серіалізація типів Python/SQLAlchemy у JSON-сумісний формат."""
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, Enum):
        return val.value
    if isinstance(val, UUID):
        return str(val)
    return val


def _deserialize_row(model_cls: type, row: dict[str, Any]) -> dict[str, Any]:
    """Десеріалізація JSON-рядка у типи колонок моделі SQLAlchemy."""
    mapper = inspect(model_cls)
    parsed: dict[str, Any] = {}
    for col in mapper.columns:
        key = col.key
        if key not in row:
            continue
        val = row[key]
        if val is None:
            parsed[key] = None
            continue
        if isinstance(col.type, DateTime) and isinstance(val, str):
            dt = datetime.fromisoformat(val)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            parsed[key] = dt
        elif isinstance(col.type, Date) and not isinstance(col.type, DateTime) and isinstance(val, str):
            parsed[key] = date.fromisoformat(val)
        else:
            parsed[key] = val
    return parsed


def _compute_data_checksum(data_dict: dict[str, list[dict[str, Any]]]) -> str:
    """Обчислює SHA-256 від канонізованого JSON-представлення даних таблиць."""
    canonical = json.dumps(
        data_dict,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _dump_tables(db: Session, models_to_dump: list[type]) -> tuple[dict[str, list[dict]], dict[str, int]]:
    """Зчитує записи вказаних таблиць БД у словники для серіалізації."""
    data: dict[str, list[dict]] = {}
    counts: dict[str, int] = {}
    for model_cls in models_to_dump:
        table_name = model_cls.__tablename__
        mapper = inspect(model_cls)
        pk_cols = [c.key for c in mapper.primary_key]
        query = db.query(model_cls)
        if pk_cols:
            query = query.order_by(*(getattr(model_cls, pk) for pk in pk_cols))
        rows = []
        for obj in query.all():
            row_dict = {
                col.key: _serialize_value(getattr(obj, col.key))
                for col in mapper.columns
            }
            rows.append(row_dict)
        data[table_name] = rows
        counts[table_name] = len(rows)
    return data, counts


def _sync_postgres_sequences(db: Session, models_to_sync: list[type]) -> None:
    """Синхронізує автоінкрементні sequence у PostgreSQL після відновлення/імпорту."""
    for model_cls in models_to_sync:
        mapper = inspect(model_cls)
        for pk_col in mapper.primary_key:
            if pk_col.autoincrement:
                table_name = model_cls.__tablename__
                col_name = pk_col.name
                db.execute(
                    text(
                        f"SELECT setval(pg_get_serial_sequence('{table_name}', '{col_name}'), "
                        f"COALESCE((SELECT MAX({col_name}) FROM {table_name}), 1), "
                        f"(SELECT COUNT(*) > 0 FROM {table_name}))"
                    )
                )


def _prune_old_backups() -> None:
    """Видаляє найстаріші резервні копії понад налаштування backup_retention_count."""
    retention = get_setting_value("backup_retention_count", 10)
    if not isinstance(retention, int) or retention <= 0:
        return
    files = sorted(
        BACKUP_DIR.glob("*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old_file in files[retention:]:
        old_file.unlink(missing_ok=True)


def create_backup(
    db: Session,
    actor_user_id: int,
    ip_address: Optional[str] = None,
) -> dict[str, Any]:
    """Створює повну JSON-резервну копію 8 таблиць БД та system_settings.json."""
    ensure_runtime_directories_and_settings()
    data, counts = _dump_tables(db, TABLE_MODELS)
    checksum = _compute_data_checksum(data)
    now_utc = datetime.now(timezone.utc)
    filename = f"sarkon_backup_{now_utc.strftime('%Y%m%d_%H%M%S')}.json"
    snapshot = {
        "schema_version": "1.0",
        "created_at_utc": now_utc.isoformat(),
        "tables_counts": counts,
        "sha256_checksum": checksum,
        "data": data,
        "system_settings": get_all_settings(),
    }
    target = BACKUP_DIR / filename
    _atomic_write_text(target, json.dumps(snapshot, ensure_ascii=False, indent=2))
    _prune_old_backups()

    write_audit_event(
        action="BACKUP_CREATED",
        entity_type="backup",
        entity_id=filename,
        actor_user_id=actor_user_id,
        details={"tables_counts": counts, "sha256_checksum": checksum},
        ip_address=ip_address,
    )
    return {
        "filename": filename,
        "created_at_utc": snapshot["created_at_utc"],
        "size_bytes": target.stat().st_size,
        "tables_counts": counts,
        "sha256_checksum": checksum,
    }


def list_backups() -> list[dict[str, Any]]:
    """Повертає перелік доступних файлів резервних копій у BACKUP_DIR."""
    ensure_runtime_directories_and_settings()
    items = []
    files = sorted(
        BACKUP_DIR.glob("*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for f in files:
        stat = f.stat()
        meta = {"filename": f.name, "size_bytes": stat.st_size}
        try:
            content = json.loads(f.read_text(encoding="utf-8"))
            meta["created_at_utc"] = content.get("created_at_utc")
            meta["tables_counts"] = content.get("tables_counts")
            meta["sha256_checksum"] = content.get("sha256_checksum")
        except (OSError, json.JSONDecodeError):
            meta["created_at_utc"] = None
        items.append(meta)
    return items


def _resolve_safe_backup_path(filename: str) -> Path:
    """Захист від path traversal: дозволяє лише чисте ім'я файлу всередині BACKUP_DIR."""
    if (
        not filename
        or Path(filename).name != filename
        or ".." in filename
        or "/" in filename
        or "\\" in filename
        or not filename.endswith(".json")
    ):
        raise AdminValidationError("Некоректне ім'я файлу резервної копії.")
    target = (BACKUP_DIR / filename).resolve()
    if target.parent != BACKUP_DIR.resolve():
        raise AdminValidationError("Доступ поза каталогом резервних копій заборонено.")
    if not target.exists() or not target.is_file():
        raise AdminNotFoundError(f"Файл резервної копії '{filename}' не знайдено.")
    return target


def restore_backup(
    db: Session,
    filename: str,
    actor_user_id: int,
    ip_address: Optional[str] = None,
) -> dict[str, Any]:
    """
    Відновлює БД та системні налаштування з резервної копії в одній транзакції:
    перевіряє SHA-256, очищає таблиці у зворотному порядку FK, вставляє у прямому
    та синхронізує sequence PostgreSQL. Не перезаписує audit.jsonl.
    """
    ensure_runtime_directories_and_settings()
    target = _resolve_safe_backup_path(filename)
    try:
        snapshot = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AdminValidationError(f"Пошкоджений файл резервної копії: {exc}") from exc

    data = snapshot.get("data")
    expected_checksum = snapshot.get("sha256_checksum")
    if not isinstance(data, dict) or not expected_checksum:
        raise AdminValidationError("Відсутні обов'язкові поля 'data' або 'sha256_checksum'.")

    actual_checksum = _compute_data_checksum(data)
    if actual_checksum != expected_checksum:
        raise AdminValidationError("Контрольна сума SHA-256 резервної копії не збігається.")

    restored_counts: dict[str, int] = {}
    try:
        for model_cls in reversed(TABLE_MODELS):
            db.query(model_cls).delete(synchronize_session=False)
        db.flush()

        for model_cls in TABLE_MODELS:
            table_name = model_cls.__tablename__
            rows = data.get(table_name, [])
            for row in rows:
                parsed = _deserialize_row(model_cls, row)
                db.add(model_cls(**parsed))
            db.flush()
            restored_counts[table_name] = len(rows)

        _sync_postgres_sequences(db, TABLE_MODELS)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise AdminValidationError(f"Помилка відновлення БД: {exc}") from exc

    if isinstance(snapshot.get("system_settings"), list):
        with _SETTINGS_LOCK:
            _atomic_write_text(
                SETTINGS_PATH,
                json.dumps(snapshot["system_settings"], ensure_ascii=False, indent=2),
            )

    write_audit_event(
        action="BACKUP_RESTORED",
        entity_type="backup",
        entity_id=filename,
        actor_user_id=actor_user_id,
        details={"restored_counts": restored_counts},
        ip_address=ip_address,
    )
    return {
        "filename": filename,
        "status": "restored",
        "tables_counts": restored_counts,
    }


def export_data(db: Session, scope: str = "full") -> dict[str, Any]:
    """Експортує дані системи (scope='full') або лише конфігурацію та вправи (scope='config')."""
    ensure_runtime_directories_and_settings()
    now_iso = datetime.now(timezone.utc).isoformat()
    if scope == "full":
        data, counts = _dump_tables(db, TABLE_MODELS)
        return {
            "schema_version": "1.0",
            "scope": "full",
            "created_at_utc": now_iso,
            "tables_counts": counts,
            "sha256_checksum": _compute_data_checksum(data),
            "data": data,
            "system_settings": get_all_settings(),
        }
    if scope == "config":
        data, counts = _dump_tables(db, [models.Exercise])
        return {
            "schema_version": "1.0",
            "scope": "config",
            "created_at_utc": now_iso,
            "tables_counts": counts,
            "sha256_checksum": _compute_data_checksum(data),
            "data": data,
            "system_settings": get_all_settings(),
        }
    raise AdminValidationError("Непідтримуваний параметр scope (дозволено 'full' або 'config').")


def import_data(
    db: Session,
    payload: dict[str, Any],
    mode: str,
    actor_user_id: int,
    ip_address: Optional[str] = None,
) -> dict[str, Any]:
    """Імпортує дані з JSON-структури в режимі 'skip' або 'update' транзакційно."""
    if mode not in ("skip", "update"):
        raise AdminValidationError("Непідтримуваний режим імпорту (дозволено 'skip' або 'update').")

    data = payload.get("data", {})
    if not isinstance(data, dict):
        raise AdminValidationError("Поле 'data' повинно бути словником таблиць.")

    summary: dict[str, dict[str, int]] = {}
    imported_models: list[type] = []
    try:
        for model_cls in TABLE_MODELS:
            table_name = model_cls.__tablename__
            rows = data.get(table_name)
            if not rows:
                continue
            imported_models.append(model_cls)
            mapper = inspect(model_cls)
            pk_col = mapper.primary_key[0].key
            inserted = 0
            updated = 0
            skipped = 0

            for row in rows:
                parsed = _deserialize_row(model_cls, row)
                pk_val = parsed.get(pk_col)
                existing = db.get(model_cls, pk_val) if pk_val is not None else None
                if existing is not None:
                    if mode == "skip":
                        skipped += 1
                        continue
                    for k, v in parsed.items():
                        if k != pk_col:
                            setattr(existing, k, v)
                    updated += 1
                else:
                    db.add(model_cls(**parsed))
                    inserted += 1

            db.flush()
            summary[table_name] = {
                "inserted": inserted,
                "updated": updated,
                "skipped": skipped,
            }

        if imported_models:
            _sync_postgres_sequences(db, imported_models)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise AdminValidationError(f"Помилка імпорту даних: {exc}") from exc

    if isinstance(payload.get("system_settings"), list):
        with _SETTINGS_LOCK:
            _atomic_write_text(
                SETTINGS_PATH,
                json.dumps(payload["system_settings"], ensure_ascii=False, indent=2),
            )

    write_audit_event(
        action="DATA_IMPORTED",
        entity_type="import",
        entity_id=mode,
        actor_user_id=actor_user_id,
        details={"mode": mode, "summary": summary},
        ip_address=ip_address,
    )
    return {"mode": mode, "summary": summary}


# ==================== GDPR ====================
def gdpr_export_user_data(
    db: Session,
    user: models.UserAccount,
    ip_address: Optional[str] = None,
) -> dict[str, Any]:
    """Формує повний експорт персональних даних поточного користувача без секретних полів."""
    uid = user.user_account_id
    devices = (
        db.query(models.Device)
        .filter(models.Device.user_account_id == uid)
        .all()
    )
    plans = (
        db.query(models.TrainingPlan)
        .filter(
            (models.TrainingPlan.athlete_id == uid)
            | (models.TrainingPlan.trainer_id == uid)
        )
        .all()
    )
    workouts = (
        db.query(models.Workout)
        .filter(models.Workout.athlete_id == uid)
        .all()
    )
    workout_ids = [w.workout_id for w in workouts]

    exercise_sets = (
        db.query(models.ExerciseSet)
        .filter(models.ExerciseSet.workout_id.in_(workout_ids))
        .all()
        if workout_ids
        else []
    )
    set_ids = [s.exercise_set_id for s in exercise_sets]

    imu_samples = (
        db.query(models.ImuSample)
        .filter(models.ImuSample.exercise_set_id.in_(set_ids))
        .all()
        if set_ids
        else []
    )
    explanations = (
        db.query(models.LlmExplanation)
        .filter(models.LlmExplanation.workout_id.in_(workout_ids))
        .all()
        if workout_ids
        else []
    )

    result = {
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
        "user_account": {
            "user_account_id": user.user_account_id,
            "email": user.email,
            "full_name": user.full_name,
            "user_role": user.user_role,
            "locale": user.locale,
            "weight_unit": user.weight_unit,
            "timezone": user.timezone,
            "is_active": user.is_active,
            "gdpr_consent": user.gdpr_consent,
            "created_at_utc": _serialize_value(user.created_at_utc),
        },
        "devices": [
            {
                "device_id": d.device_id,
                "device_uid": d.device_uid,
                "sampling_rate_hz": d.sampling_rate_hz,
                "offset_ax": d.offset_ax,
                "offset_ay": d.offset_ay,
                "offset_az": d.offset_az,
                "offset_gx": d.offset_gx,
                "offset_gy": d.offset_gy,
                "offset_gz": d.offset_gz,
                "is_active": d.is_active,
            }
            for d in devices
        ],
        "training_plans": [
            {
                "training_plan_id": p.training_plan_id,
                "trainer_id": p.trainer_id,
                "athlete_id": p.athlete_id,
                "title": p.title,
                "description": p.description,
                "start_date": _serialize_value(p.start_date),
                "end_date": _serialize_value(p.end_date),
                "status": p.status,
            }
            for p in plans
        ],
        "workouts": [
            {
                "workout_id": w.workout_id,
                "training_plan_id": w.training_plan_id,
                "device_id": w.device_id,
                "started_at_utc": _serialize_value(w.started_at_utc),
                "ended_at_utc": _serialize_value(w.ended_at_utc),
                "status": w.status,
                "notes": w.notes,
            }
            for w in workouts
        ],
        "exercise_sets": [
            {
                "exercise_set_id": s.exercise_set_id,
                "workout_id": s.workout_id,
                "exercise_id": s.exercise_id,
                "set_order": s.set_order,
                "weight_kg": s.weight_kg,
                "reps_count": s.reps_count,
                "avg_tempo_sec": s.avg_tempo_sec,
                "amplitude_stability": s.amplitude_stability,
                "technique_deviation": s.technique_deviation,
                "tonnage_kg": s.tonnage_kg,
                "is_corrected": s.is_corrected,
                "corrected_reps": s.corrected_reps,
                "corrected_weight_kg": s.corrected_weight_kg,
            }
            for s in exercise_sets
        ],
        "imu_samples": [
            {
                "imu_sample_id": m.imu_sample_id,
                "exercise_set_id": m.exercise_set_id,
                "timestamp_utc": _serialize_value(m.timestamp_utc),
                "ax": m.ax,
                "ay": m.ay,
                "az": m.az,
                "gx": m.gx,
                "gy": m.gy,
                "gz": m.gz,
                "has_contact": m.has_contact,
            }
            for m in imu_samples
        ],
        "llm_explanations": [
            {
                "llm_explanation_id": e.llm_explanation_id,
                "workout_id": e.workout_id,
                "compared_workout_id": e.compared_workout_id,
                "locale": e.locale,
                "explanation_text": e.explanation_text,
                "created_at_utc": _serialize_value(e.created_at_utc),
            }
            for e in explanations
        ],
    }

    write_audit_event(
        action="GDPR_EXPORT",
        entity_type="user_account",
        entity_id=uid,
        actor_user_id=uid,
        details={"workouts_count": len(workouts), "devices_count": len(devices)},
        ip_address=ip_address,
    )
    return result


def gdpr_update_consent(
    db: Session,
    user: models.UserAccount,
    gdpr_consent: bool,
    deactivate: bool = False,
    ip_address: Optional[str] = None,
) -> models.UserAccount:
    """Оновлює або відкликає згоду GDPR з опціональною деактивацією облікового запису."""
    user.gdpr_consent = gdpr_consent
    if deactivate:
        user.is_active = False
    db.commit()
    db.refresh(user)

    write_audit_event(
        action="GDPR_CONSENT_UPDATED",
        entity_type="user_account",
        entity_id=user.user_account_id,
        actor_user_id=user.user_account_id,
        details={"gdpr_consent": gdpr_consent, "deactivated": deactivate},
        ip_address=ip_address,
    )
    return user


def _cascade_delete_user_records(db: Session, user: models.UserAccount) -> None:
    """Транзакційне видалення користувача та всіх пов'язаних з ним записів у зворотному порядку FK."""
    uid = user.user_account_id
    try:
        workout_ids = [
            row[0]
            for row in db.query(models.Workout.workout_id)
            .filter(models.Workout.athlete_id == uid)
            .all()
        ]
        if workout_ids:
            set_ids = [
                row[0]
                for row in db.query(models.ExerciseSet.exercise_set_id)
                .filter(models.ExerciseSet.workout_id.in_(workout_ids))
                .all()
            ]
            db.query(models.LlmExplanation).filter(
                models.LlmExplanation.workout_id.in_(workout_ids)
            ).delete(synchronize_session=False)
            if set_ids:
                db.query(models.ImuSample).filter(
                    models.ImuSample.exercise_set_id.in_(set_ids)
                ).delete(synchronize_session=False)
            db.query(models.ExerciseSet).filter(
                models.ExerciseSet.workout_id.in_(workout_ids)
            ).delete(synchronize_session=False)
            db.query(models.Workout).filter(
                models.Workout.workout_id.in_(workout_ids)
            ).delete(synchronize_session=False)

        db.query(models.TrainingPlan).filter(
            (models.TrainingPlan.athlete_id == uid)
            | (models.TrainingPlan.trainer_id == uid)
        ).delete(synchronize_session=False)
        db.query(models.Device).filter(
            models.Device.user_account_id == uid
        ).delete(synchronize_session=False)
        db.query(models.UserAccount).filter(
            models.UserAccount.user_account_id == uid
        ).delete(synchronize_session=False)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise


def gdpr_erasure_user(
    db: Session,
    user: models.UserAccount,
    ip_address: Optional[str] = None,
) -> dict[str, Any]:
    """
    Виконує право на забуття (GDPR Erasure): каскадно видаляє користувача та всі його дані,
    записуючи знеособлену подію GDPR_ERASURE без жодних PII.
    """
    if user.user_role == "admin" and user.is_active:
        active_admins = (
            db.query(models.UserAccount)
            .filter(
                models.UserAccount.user_role == "admin",
                models.UserAccount.is_active.is_(True),
            )
            .count()
        )
        if active_admins <= 1:
            raise AdminValidationError(
                "Неможливо видалити єдиного активного адміністратора системи."
            )

    _cascade_delete_user_records(db, user)

    write_audit_event(
        action="GDPR_ERASURE",
        entity_type="user_account",
        entity_id=None,
        actor_user_id=None,
        details={"erased": True},
        ip_address=ip_address,
    )
    return {"status": "erased", "detail": "Персональні дані користувача повністю видалено."}


# ==================== TLS / SSL сертифікати ====================
def _build_cert_status_dict(cert: x509.Certificate, status_override: Optional[str] = None) -> dict[str, Any]:
    """Формує метадані X.509 сертифіката без розкриття приватного ключа."""
    now = datetime.now(timezone.utc)
    not_before = cert.not_valid_before_utc
    not_after = cert.not_valid_after_utc
    days_remaining = (not_after - now).days

    if status_override:
        cert_status = status_override
    elif now > not_after or days_remaining < 0:
        cert_status = "expired"
    elif days_remaining <= 30:
        cert_status = "expiring_soon"
    else:
        cert_status = "valid"

    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    return {
        "status": cert_status,
        "subject": cert.subject.rfc4514_string(),
        "issuer": cert.issuer.rfc4514_string(),
        "serial_number": format(cert.serial_number, "x"),
        "sha256_fingerprint": fingerprint,
        "not_valid_before_utc": not_before.isoformat(),
        "not_valid_after_utc": not_after.isoformat(),
        "days_remaining": days_remaining,
    }


def get_tls_certificate_status() -> dict[str, Any]:
    """Зчитує certs/server.crt та повертає поточний статус TLS-сертифіката."""
    ensure_runtime_directories_and_settings()
    if not SERVER_CERT_PATH.exists():
        return {
            "status": "missing",
            "subject": None,
            "issuer": None,
            "serial_number": None,
            "sha256_fingerprint": None,
            "not_valid_before_utc": None,
            "not_valid_after_utc": None,
            "days_remaining": None,
        }
    cert_bytes = SERVER_CERT_PATH.read_bytes()
    cert = x509.load_pem_x509_certificate(cert_bytes)
    return _build_cert_status_dict(cert)


def generate_tls_certificate(
    validity_days: int = 365,
    common_name: str = "localhost",
    actor_user_id: Optional[int] = None,
    ip_address: Optional[str] = None,
) -> dict[str, Any]:
    """Генерує самопідписаний RSA-2048 X.509 v3 сертифікат та зберігає в certs/server.crt і server.key."""
    if validity_days < 1 or validity_days > 3650:
        raise AdminValidationError("Термін дії сертифіката має бути від 1 до 3650 днів.")
    ensure_runtime_directories_and_settings()

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(timezone.utc)
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "UA"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Sarkon"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ]
    )
    san = x509.SubjectAlternativeName(
        [
            x509.DNSName("localhost"),
            x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
        ]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=validity_days))
        .add_extension(san, critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(private_key, hashes.SHA256())
    )

    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )

    _atomic_write_bytes(SERVER_CERT_PATH, cert_pem)
    _atomic_write_bytes(SERVER_KEY_PATH, key_pem)

    status_info = _build_cert_status_dict(cert)
    write_audit_event(
        action="TLS_CERT_GENERATED",
        entity_type="tls_certificate",
        entity_id=status_info["serial_number"],
        actor_user_id=actor_user_id,
        details={"validity_days": validity_days, "common_name": common_name},
        ip_address=ip_address,
    )
    return status_info


def upload_tls_certificate(
    cert_pem: bytes,
    key_pem: bytes,
    actor_user_id: Optional[int] = None,
    ip_address: Optional[str] = None,
) -> dict[str, Any]:
    """
    Перевіряє PEM-сертифікат та приватний ключ (формат, відповідність ключів, термін дії)
    перед атомарним збереженням у certs/server.crt і certs/server.key.
    """
    ensure_runtime_directories_and_settings()
    try:
        cert = x509.load_pem_x509_certificate(cert_pem)
    except Exception as exc:
        raise AdminValidationError(f"Некоректний PEM-сертифікат: {exc}") from exc

    try:
        private_key = serialization.load_pem_private_key(key_pem, password=None)
    except Exception as exc:
        raise AdminValidationError(f"Некоректний PEM-приватний ключ: {exc}") from exc

    cert_pub = cert.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    key_pub = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    if cert_pub != key_pub:
        raise AdminValidationError("Публічний ключ сертифіката не відповідає приватному ключу.")

    if cert.not_valid_after_utc <= datetime.now(timezone.utc):
        raise AdminValidationError("Термін дії завантаженого сертифіката вже закінчився.")

    _atomic_write_bytes(SERVER_CERT_PATH, cert_pem)
    _atomic_write_bytes(SERVER_KEY_PATH, key_pem)

    status_info = _build_cert_status_dict(cert)
    write_audit_event(
        action="TLS_CERT_UPLOADED",
        entity_type="tls_certificate",
        entity_id=status_info["serial_number"],
        actor_user_id=actor_user_id,
        details={"sha256_fingerprint": status_info["sha256_fingerprint"]},
        ip_address=ip_address,
    )
    return status_info
