from datetime import date, datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


# --- UserAccount ---
class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=72)
    full_name: str = Field(min_length=1, max_length=150)
    user_role: Literal["athlete", "trainer", "admin"] = "athlete"
    locale: Literal["uk-UA", "en-US"] = "uk-UA"
    weight_unit: Literal["kg", "lbs"] = "kg"
    timezone: str = Field(default="UTC", max_length=64)
    gdpr_consent: bool = True


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    locale: Optional[Literal["uk-UA", "en-US"]] = None
    weight_unit: Optional[Literal["kg", "lbs"]] = None
    timezone: Optional[str] = Field(default=None, max_length=64)
    is_active: Optional[bool] = None
    gdpr_consent: Optional[bool] = None


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_account_id: int
    email: EmailStr
    full_name: str
    user_role: str
    locale: str
    weight_unit: str
    timezone: str
    is_active: bool
    gdpr_consent: bool
    created_at_utc: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


# --- Device ---
class DeviceCreate(BaseModel):
    device_uid: str = Field(min_length=2, max_length=100)
    sampling_rate_hz: int = Field(default=50, gt=0)
    offset_ax: float = 0.0
    offset_ay: float = 0.0
    offset_az: float = 0.0
    offset_gx: float = 0.0
    offset_gy: float = 0.0
    offset_gz: float = 0.0


class DeviceUpdate(BaseModel):
    sampling_rate_hz: Optional[int] = Field(default=None, gt=0)
    offset_ax: Optional[float] = None
    offset_ay: Optional[float] = None
    offset_az: Optional[float] = None
    offset_gx: Optional[float] = None
    offset_gy: Optional[float] = None
    offset_gz: Optional[float] = None
    is_active: Optional[bool] = None


class DeviceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    device_id: int
    user_account_id: int
    device_uid: str
    sampling_rate_hz: int
    offset_ax: float
    offset_ay: float
    offset_az: float
    offset_gx: float
    offset_gy: float
    offset_gz: float
    is_active: bool


class DeviceCreateResponse(DeviceResponse):
    api_key: str


# --- Exercise ---
class ExerciseCreate(BaseModel):
    name_uk: str = Field(min_length=1, max_length=150)
    name_en: str = Field(min_length=1, max_length=150)
    muscle_group: str = Field(min_length=1, max_length=100)
    movement_type: str = Field(min_length=1, max_length=50)


class ExerciseUpdate(BaseModel):
    name_uk: Optional[str] = Field(default=None, min_length=1, max_length=150)
    name_en: Optional[str] = Field(default=None, min_length=1, max_length=150)
    muscle_group: Optional[str] = Field(default=None, min_length=1, max_length=100)
    movement_type: Optional[str] = Field(default=None, min_length=1, max_length=50)


class ExerciseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exercise_id: int
    name_uk: str
    name_en: str
    muscle_group: str
    movement_type: str


# --- TrainingPlan ---
class TrainingPlanCreate(BaseModel):
    trainer_id: int
    athlete_id: int
    title: str = Field(min_length=1, max_length=200)
    description: Optional[str] = None
    start_date: date
    end_date: Optional[date] = None
    status: Literal["draft", "active", "completed", "archived"] = "active"


class TrainingPlanUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    status: Optional[Literal["draft", "active", "completed", "archived"]] = None


class TrainingPlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    training_plan_id: int
    trainer_id: int
    athlete_id: int
    title: str
    description: Optional[str]
    start_date: date
    end_date: Optional[date]
    status: str


# --- Workout ---
class WorkoutCreate(BaseModel):
    athlete_id: int
    training_plan_id: Optional[int] = None
    device_id: Optional[int] = None
    started_at_utc: Optional[datetime] = None
    ended_at_utc: Optional[datetime] = None
    status: Literal["in_progress", "completed", "cancelled"] = "in_progress"
    notes: Optional[str] = None


class WorkoutUpdate(BaseModel):
    training_plan_id: Optional[int] = None
    device_id: Optional[int] = None
    ended_at_utc: Optional[datetime] = None
    status: Optional[Literal["in_progress", "completed", "cancelled"]] = None
    notes: Optional[str] = None


class WorkoutResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    workout_id: int
    athlete_id: int
    training_plan_id: Optional[int]
    device_id: Optional[int]
    started_at_utc: datetime
    ended_at_utc: Optional[datetime]
    status: str
    notes: Optional[str]


# --- ExerciseSet ---
class ExerciseSetCreate(BaseModel):
    workout_id: int
    exercise_id: int
    set_order: int = Field(gt=0)
    weight_kg: float = Field(default=0.0, ge=0)
    reps_count: int = Field(default=0, ge=0)
    avg_tempo_sec: Optional[float] = Field(default=None, gt=0)
    amplitude_stability: Optional[float] = Field(default=None, ge=0)
    technique_deviation: Optional[float] = Field(default=None, ge=0)
    tonnage_kg: Optional[float] = Field(default=None, ge=0)


class ExerciseSetUpdate(BaseModel):
    weight_kg: Optional[float] = Field(default=None, ge=0)
    reps_count: Optional[int] = Field(default=None, ge=0)
    avg_tempo_sec: Optional[float] = Field(default=None, gt=0)
    amplitude_stability: Optional[float] = Field(default=None, ge=0)
    technique_deviation: Optional[float] = Field(default=None, ge=0)
    tonnage_kg: Optional[float] = Field(default=None, ge=0)
    is_corrected: Optional[bool] = None
    corrected_reps: Optional[int] = Field(default=None, ge=0)
    corrected_weight_kg: Optional[float] = Field(default=None, ge=0)


class ExerciseSetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exercise_set_id: int
    workout_id: int
    exercise_id: int
    set_order: int
    weight_kg: float
    reps_count: int
    avg_tempo_sec: Optional[float]
    amplitude_stability: Optional[float]
    technique_deviation: Optional[float]
    tonnage_kg: float
    is_corrected: bool
    corrected_reps: Optional[int]
    corrected_weight_kg: Optional[float]


# --- ImuSample ---
class ImuSampleCreate(BaseModel):
    timestamp_utc: Optional[datetime] = None
    ax: float
    ay: float
    az: float
    gx: float
    gy: float
    gz: float
    has_contact: bool = True


class ImuBatchCreate(BaseModel):
    exercise_set_id: int
    samples: list[ImuSampleCreate] = Field(min_length=1)


class ImuSampleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    imu_sample_id: int
    exercise_set_id: int
    timestamp_utc: datetime
    ax: float
    ay: float
    az: float
    gx: float
    gy: float
    gz: float
    has_contact: bool


# --- LlmExplanation ---
class LlmExplanationCreate(BaseModel):
    workout_id: int
    compared_workout_id: Optional[int] = None
    locale: Literal["uk-UA", "en-US"] = "uk-UA"
    explanation_text: str = Field(min_length=1)


class LlmExplanationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    llm_explanation_id: int
    workout_id: int
    compared_workout_id: Optional[int]
    locale: str
    explanation_text: str
    created_at_utc: datetime


# --- Бізнес-аналітика та IMU (ЛР №3) ---
class ExerciseSetCorrectRequest(BaseModel):
    """Запит на ручне коригування повторень або ваги підходу."""
    corrected_reps: Optional[int] = Field(default=None, ge=0)
    corrected_weight_kg: Optional[float] = Field(default=None, ge=0)
    is_corrected: bool = True


class ImuAnalysisResponse(BaseModel):
    """Результат математичного аналізу IMU-сигналу для підходу."""
    exercise_set_id: int
    active_samples_count: int
    total_samples_count: int
    sampling_rate_hz: float
    reps_count: int
    avg_tempo_sec: Optional[float]
    amplitude_stability: Optional[float]
    technique_deviation: Optional[float]
    tonnage_kg: float
    is_corrected: bool


class ExerciseSummaryItem(BaseModel):
    """Агреговані показники вправи у межах тренування."""
    exercise_id: int
    exercise_name: str
    sets_count: int
    total_reps: int
    total_tonnage_kg: float
    total_tonnage: float
    avg_tempo_sec: Optional[float]
    avg_amplitude_stability: Optional[float]
    avg_technique_deviation: Optional[float]


class WorkoutSummaryResponse(BaseModel):
    """Локалізована зведена аналітика тренування."""
    workout_id: int
    athlete_id: int
    status: str
    locale: str
    text_direction: Literal["ltr"] = "ltr"
    weight_unit: str
    timezone: str
    started_at_local: Optional[str]
    ended_at_local: Optional[str]
    total_sets: int
    total_reps: int
    total_tonnage_kg: float
    total_tonnage: float
    avg_amplitude_stability: Optional[float]
    avg_technique_deviation: Optional[float]
    exercises: list[ExerciseSummaryItem]


class WorkoutDeltaItem(BaseModel):
    """Дельта показників спільної вправи між поточним і попереднім тренуванням."""
    exercise_id: int
    exercise_name: str
    current_tonnage: float
    previous_tonnage: float
    tonnage_delta_pct: Optional[float]
    tempo_delta_sec: Optional[float]
    stability_delta: Optional[float]


class WorkoutCompareResponse(BaseModel):
    """Результат порівняння тренування з попереднім аналогічним."""
    workout_id: int
    compared_workout_id: Optional[int]
    locale: str
    text_direction: Literal["ltr"] = "ltr"
    weight_unit: str
    current_summary: WorkoutSummaryResponse
    deltas: list[WorkoutDeltaItem]


class WorkoutExplainResponse(BaseModel):
    """Згенероване текстове пояснення тренування (Gemini або шаблонний fallback)."""
    llm_explanation_id: int
    workout_id: int
    compared_workout_id: Optional[int]
    locale: str
    text_direction: Literal["ltr"] = "ltr"
    explanation_text: str
    created_at_utc: datetime
    generation_mode: Literal["gemini", "fallback"]


class LocalizedExerciseItem(BaseModel):
    """Локалізований запис довідника вправ."""
    exercise_id: int
    name: str
    name_uk: str
    name_en: str
    muscle_group: str
    movement_type: str


class LocalizedExercisesResponse(BaseModel):
    """Відповідь зі списком локалізованих та відсортованих вправ."""
    locale: str
    text_direction: Literal["ltr"] = "ltr"
    items: list[LocalizedExerciseItem]


class LocalizedProfileSummaryResponse(BaseModel):
    """Локалізований підсумок профілю користувача."""
    user_account_id: int
    email: EmailStr
    full_name: str
    user_role: str
    locale: str
    text_direction: Literal["ltr"] = "ltr"
    weight_unit: str
    timezone: str
    created_at_local: Optional[str]
    example_weight_100kg_converted: float


# --- Адміністрування та GDPR (ЛР №3) ---
class GdprConsentUpdate(BaseModel):
    """Оновлення або відкликання згоди GDPR."""
    gdpr_consent: bool
    deactivate: bool = False


class AdminUserStatusUpdate(BaseModel):
    """Зміна статусу активності користувача адміністратором."""
    is_active: bool


class AdminUserRoleUpdate(BaseModel):
    """Зміна ролі користувача адміністратором."""
    user_role: Literal["athlete", "trainer", "admin"]


class SystemSettingResponse(BaseModel):
    """Схема системного налаштування."""
    setting_key: str
    setting_value: Any
    value_type: Literal["string", "int", "bool", "float"]
    description_uk: str
    description_en: str
    updated_by_id: Optional[int] = None
    updated_at_utc: Optional[str] = None


class SystemSettingUpdate(BaseModel):
    """Запит на оновлення значення системного налаштування."""
    setting_value: Any


class AuditLogItem(BaseModel):
    """Запис журналу аудиту."""
    timestamp: str
    actor_user_id: Optional[int] = None
    action: str
    entity_type: str
    entity_id: Optional[str] = None
    details: dict[str, Any] = Field(default_factory=dict)
    ip_address: Optional[str] = None


class AuditLogResponse(BaseModel):
    """Сторінковий список записів журналу аудиту."""
    total: int
    items: list[AuditLogItem]


class BackupInfoResponse(BaseModel):
    """Метадані файлу резервної копії."""
    filename: str
    created_at_utc: Optional[str] = None
    size_bytes: int
    tables_counts: Optional[dict[str, int]] = None
    sha256_checksum: Optional[str] = None


class BackupRestoreResponse(BaseModel):
    """Результат відновлення резервної копії."""
    filename: str
    status: str
    tables_counts: dict[str, int]


class DataImportRequest(BaseModel):
    """Структура JSON для імпорту даних адміністратором."""
    schema_version: Optional[str] = "1.0"
    data: dict[str, list[dict[str, Any]]]
    system_settings: Optional[list[dict[str, Any]]] = None


class TlsCertificateStatusResponse(BaseModel):
    """Статус TLS/SSL-сертифіката без приватного ключа."""
    status: Literal["missing", "expired", "expiring_soon", "valid"]
    subject: Optional[str] = None
    issuer: Optional[str] = None
    serial_number: Optional[str] = None
    sha256_fingerprint: Optional[str] = None
    not_valid_before_utc: Optional[str] = None
    not_valid_after_utc: Optional[str] = None
    days_remaining: Optional[int] = None


class TlsCertificateGenerateRequest(BaseModel):
    """Параметри генерації самопідписаного TLS-сертифіката."""
    validity_days: int = Field(default=365, ge=1, le=3650)
    common_name: str = Field(default="localhost", min_length=1, max_length=128)