from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from sqlalchemy.orm import Session

import auth
import models
import schemas
from database import get_db
from services import admin_service

router = APIRouter()


def _client_ip(request: Request) -> Optional[str]:
    """Безпечно отримує IP-адресу клієнта з HTTP-запиту."""
    return request.client.host if request.client else None


def _map_admin_error(exc: Exception) -> HTTPException:
    """Перетворює винятки сервісу адміністрування на HTTP 400 або 404."""
    if isinstance(exc, admin_service.AdminNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, admin_service.AdminValidationError):
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


# ==================== GDPR (поточний користувач) ====================
@router.get("/users/me/gdpr-export", tags=["GDPR"])
def gdpr_export_me(
    request: Request,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Експорт усіх персональних даних поточного користувача (без секретних полів)."""
    return admin_service.gdpr_export_user_data(
        db=db, user=current_user, ip_address=_client_ip(request)
    )


@router.patch(
    "/users/me/gdpr-consent",
    response_model=schemas.UserResponse,
    tags=["GDPR"],
)
def gdpr_update_consent_me(
    data: schemas.GdprConsentUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Оновлення або відкликання згоди GDPR (з опціональною деактивацією акаунта)."""
    return admin_service.gdpr_update_consent(
        db=db,
        user=current_user,
        gdpr_consent=data.gdpr_consent,
        deactivate=data.deactivate,
        ip_address=_client_ip(request),
    )


@router.delete("/users/me/gdpr-erasure", tags=["GDPR"])
def gdpr_erasure_me(
    request: Request,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Повне видалення персональних даних користувача (право на забуття) зі знеособленим аудитом."""
    try:
        return admin_service.gdpr_erasure_user(
            db=db, user=current_user, ip_address=_client_ip(request)
        )
    except (admin_service.AdminValidationError, admin_service.AdminNotFoundError) as exc:
        raise _map_admin_error(exc) from exc


# ==================== Адміністрування користувачів ====================
@router.get(
    "/admin/users",
    response_model=list[schemas.UserResponse],
    tags=["Admin"],
)
def admin_list_users(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    user_role: Optional[str] = Query(default=None),
    is_active: Optional[bool] = Query(default=None),
    db: Session = Depends(get_db),
    _: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Список користувачів з фільтрацією за роллю та статусом активності."""
    return admin_service.list_users_filtered(
        db=db, skip=skip, limit=limit, user_role=user_role, is_active=is_active
    )


@router.patch(
    "/admin/users/{user_id}/status",
    response_model=schemas.UserResponse,
    tags=["Admin"],
)
def admin_update_user_status(
    user_id: int,
    data: schemas.AdminUserStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_admin: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Блокування або розблокування облікового запису користувача."""
    try:
        return admin_service.update_user_status(
            db=db,
            target_user_id=user_id,
            is_active=data.is_active,
            actor_user=current_admin,
            ip_address=_client_ip(request),
        )
    except (admin_service.AdminValidationError, admin_service.AdminNotFoundError) as exc:
        raise _map_admin_error(exc) from exc


@router.patch(
    "/admin/users/{user_id}/role",
    response_model=schemas.UserResponse,
    tags=["Admin"],
)
def admin_update_user_role(
    user_id: int,
    data: schemas.AdminUserRoleUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_admin: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Зміна ролі користувача із захистом єдиного активного адміністратора."""
    try:
        return admin_service.update_user_role(
            db=db,
            target_user_id=user_id,
            new_role=data.user_role,
            actor_user=current_admin,
            ip_address=_client_ip(request),
        )
    except (admin_service.AdminValidationError, admin_service.AdminNotFoundError) as exc:
        raise _map_admin_error(exc) from exc


@router.delete(
    "/admin/users/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Admin"],
)
def admin_delete_user(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_admin: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Видалення користувача адміністратором."""
    try:
        admin_service.delete_user_admin(
            db=db,
            target_user_id=user_id,
            actor_user=current_admin,
            ip_address=_client_ip(request),
        )
    except (admin_service.AdminValidationError, admin_service.AdminNotFoundError) as exc:
        raise _map_admin_error(exc) from exc


# ==================== Системні налаштування ====================
@router.get(
    "/admin/settings",
    response_model=list[schemas.SystemSettingResponse],
    tags=["Admin"],
)
def admin_get_settings(
    _: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Повертає всі параметри конфігурації із storage/system_settings.json."""
    return admin_service.get_all_settings()


@router.patch(
    "/admin/settings/{setting_key}",
    response_model=schemas.SystemSettingResponse,
    tags=["Admin"],
)
def admin_update_setting(
    setting_key: str,
    data: schemas.SystemSettingUpdate,
    request: Request,
    current_admin: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Оновлює значення системного налаштування зі строгою перевіркою типу."""
    try:
        return admin_service.update_setting(
            setting_key=setting_key,
            new_value=data.setting_value,
            actor_user_id=current_admin.user_account_id,
            ip_address=_client_ip(request),
        )
    except (admin_service.AdminValidationError, admin_service.AdminNotFoundError) as exc:
        raise _map_admin_error(exc) from exc


# ==================== Журнал аудиту ====================
@router.get(
    "/admin/audit-logs",
    response_model=schemas.AuditLogResponse,
    tags=["Admin"],
)
def admin_get_audit_logs(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
    actor_user_id: Optional[int] = Query(default=None),
    action: Optional[str] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    _: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Читає події аудиту зі storage/audit.jsonl з фільтрами та пагінацією."""
    return admin_service.read_audit_events(
        skip=skip,
        limit=limit,
        actor_user_id=actor_user_id,
        action=action,
        date_from=date_from,
        date_to=date_to,
    )


# ==================== Резервні копії, експорт та імпорт ====================
@router.post(
    "/admin/backups",
    response_model=schemas.BackupInfoResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Admin"],
)
def admin_create_backup(
    request: Request,
    db: Session = Depends(get_db),
    current_admin: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Створює повну резервну копію БД та system_settings.json з SHA-256 підписом."""
    return admin_service.create_backup(
        db=db,
        actor_user_id=current_admin.user_account_id,
        ip_address=_client_ip(request),
    )


@router.get(
    "/admin/backups",
    response_model=list[schemas.BackupInfoResponse],
    tags=["Admin"],
)
def admin_list_backups(
    _: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Повертає перелік наявних резервних копій."""
    return admin_service.list_backups()


@router.post(
    "/admin/backups/{filename}/restore",
    response_model=schemas.BackupRestoreResponse,
    tags=["Admin"],
)
def admin_restore_backup(
    filename: str,
    request: Request,
    db: Session = Depends(get_db),
    current_admin: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Відновлює БД та системні налаштування з резервної копії в одній транзакції."""
    try:
        return admin_service.restore_backup(
            db=db,
            filename=filename,
            actor_user_id=current_admin.user_account_id,
            ip_address=_client_ip(request),
        )
    except (admin_service.AdminValidationError, admin_service.AdminNotFoundError) as exc:
        raise _map_admin_error(exc) from exc


@router.get("/admin/export", tags=["Admin"])
def admin_export_data(
    scope: str = Query(default="full"),
    db: Session = Depends(get_db),
    _: models.UserAccount = Depends(auth.require_roles("admin")),
) -> dict[str, Any]:
    """Експортує всю БД (scope=full) або налаштування та довідник вправ (scope=config)."""
    try:
        return admin_service.export_data(db=db, scope=scope)
    except admin_service.AdminValidationError as exc:
        raise _map_admin_error(exc) from exc


@router.post("/admin/import", tags=["Admin"])
def admin_import_data(
    payload: schemas.DataImportRequest,
    request: Request,
    mode: str = Query(default="skip"),
    db: Session = Depends(get_db),
    current_admin: models.UserAccount = Depends(auth.require_roles("admin")),
) -> dict[str, Any]:
    """Імпортує дані в режимі skip (пропускати дублікати) або update (оновлювати існуючі)."""
    try:
        return admin_service.import_data(
            db=db,
            payload=payload.model_dump(),
            mode=mode,
            actor_user_id=current_admin.user_account_id,
            ip_address=_client_ip(request),
        )
    except admin_service.AdminValidationError as exc:
        raise _map_admin_error(exc) from exc


# ==================== TLS / SSL сертифікати ====================
@router.get(
    "/admin/certificates/status",
    response_model=schemas.TlsCertificateStatusResponse,
    tags=["Admin"],
)
def admin_tls_status(
    _: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Перевіряє статус та метадані поточного TLS-сертифіката сервера."""
    return admin_service.get_tls_certificate_status()


@router.post(
    "/admin/certificates/generate",
    response_model=schemas.TlsCertificateStatusResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Admin"],
)
def admin_tls_generate(
    request: Request,
    data: schemas.TlsCertificateGenerateRequest = schemas.TlsCertificateGenerateRequest(),
    current_admin: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Генерує самопідписаний RSA-2048 X.509 v3 TLS-сертифікат у каталозі certs/."""
    try:
        return admin_service.generate_tls_certificate(
            validity_days=data.validity_days,
            common_name=data.common_name,
            actor_user_id=current_admin.user_account_id,
            ip_address=_client_ip(request),
        )
    except admin_service.AdminValidationError as exc:
        raise _map_admin_error(exc) from exc


@router.post(
    "/admin/certificates/upload",
    response_model=schemas.TlsCertificateStatusResponse,
    tags=["Admin"],
)
async def admin_tls_upload(
    request: Request,
    cert_file: UploadFile = File(...),
    key_file: UploadFile = File(...),
    current_admin: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Завантажує та валідує PEM-сертифікат і приватний ключ (не повертаючи ключ у відповіді)."""
    cert_bytes = await cert_file.read()
    key_bytes = await key_file.read()
    try:
        return admin_service.upload_tls_certificate(
            cert_pem=cert_bytes,
            key_pem=key_bytes,
            actor_user_id=current_admin.user_account_id,
            ip_address=_client_ip(request),
        )
    except admin_service.AdminValidationError as exc:
        raise _map_admin_error(exc) from exc
