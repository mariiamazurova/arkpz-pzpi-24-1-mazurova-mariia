from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import auth
import crud
import models
import schemas
from database import get_db
from services import admin_service

router = APIRouter()


def _handle_integrity_error(err: IntegrityError) -> None:
    """Перетворює помилку цілісності PostgreSQL на HTTP 400 Bad Request."""
    detail = str(err.orig) if err.orig else "Database integrity constraint violated"
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=detail,
    )


# ==================== Auth ====================
@router.post(
    "/auth/register",
    response_model=schemas.UserResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Auth"],
)
def register_user(data: schemas.UserCreate, db: Session = Depends(get_db)):
    """Реєстрація нового користувача в системі."""
    if crud.get_user_by_email(db, data.email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User with this email already exists",
        )
    try:
        return crud.create_user(db, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.post("/auth/login", response_model=schemas.TokenResponse, tags=["Auth"])
def login_user(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    """Автентифікація користувача та видача JWT-токена."""
    user = crud.get_user_by_email(db, form_data.username)
    if not user or not auth.verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )
    token = auth.create_access_token(user.user_account_id, user.user_role)
    return schemas.TokenResponse(access_token=token)


@router.get("/auth/me", response_model=schemas.UserResponse, tags=["Auth"])
def read_current_user(
    current_user: models.UserAccount = Depends(auth.get_current_user),
):
    """Отримання профілю поточного автентифікованого користувача."""
    return current_user


# ==================== Users ====================
@router.get("/users", response_model=list[schemas.UserResponse], tags=["Users"])
def list_users(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Перелік користувачів (лише для адміністратора)."""
    return crud.get_users(db, skip=skip, limit=limit)


@router.get("/users/{user_id}", response_model=schemas.UserResponse, tags=["Users"])
def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.get_current_user),
):
    """Перегляд профілю користувача (власник або адміністратор)."""
    auth.ensure_owner_or_roles(current_user, user_id, "admin")
    user = crud.get_user_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.patch("/users/{user_id}", response_model=schemas.UserResponse, tags=["Users"])
def update_user(
    user_id: int,
    data: schemas.UserUpdate,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.get_current_user),
):
    """Оновлення профілю користувача (власник або адміністратор)."""
    auth.ensure_owner_or_roles(current_user, user_id, "admin")
    if (
        data.is_active is not None
        and auth.extract_role_value(current_user) != "admin"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrator can change is_active",
        )
    user = crud.get_user_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    try:
        return crud.update_user(db, user, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.delete(
    "/users/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Users"],
)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.get_current_user),
):
    """Видалення користувача (власник або адміністратор)."""
    auth.ensure_owner_or_roles(current_user, user_id, "admin")
    user = crud.get_user_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    crud.delete_user(db, user)


# ==================== Devices ====================
@router.post(
    "/devices",
    response_model=schemas.DeviceCreateResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Devices"],
)
def create_device(
    data: schemas.DeviceCreate,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.require_roles("athlete")),
):
    """Реєстрація IoT-пристрою спортсменом (одноразово повертає API-ключ)."""
    try:
        device, raw_key = crud.create_device(db, current_user.user_account_id, data)
    except IntegrityError as err:
        _handle_integrity_error(err)
    base_data = schemas.DeviceResponse.model_validate(device).model_dump()
    return schemas.DeviceCreateResponse(**base_data, api_key=raw_key)


@router.get("/devices", response_model=list[schemas.DeviceResponse], tags=["Devices"])
def list_devices(
    owner_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.require_roles("athlete", "admin")),
):
    """Перелік пристроїв: спортсмен бачить лише свої, адміністратор — усі або за фільтром."""
    effective_owner = (
        current_user.user_account_id
        if auth.extract_role_value(current_user) == "athlete"
        else owner_id
    )
    return crud.get_devices(db, owner_id=effective_owner)


@router.patch(
    "/devices/{device_id}",
    response_model=schemas.DeviceResponse,
    tags=["Devices"],
)
def update_device(
    device_id: int,
    data: schemas.DeviceUpdate,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.require_roles("athlete", "admin")),
):
    """Оновлення параметрів калібрування або активності пристрою (власник чи адмін)."""
    device = crud.get_device_by_id(db, device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    auth.ensure_owner_or_roles(current_user, device.user_account_id, "admin")
    try:
        return crud.update_device(db, device, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.delete(
    "/devices/{device_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Devices"],
)
def delete_device(
    device_id: int,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.require_roles("athlete", "admin")),
):
    """Видалення пристрою (власник або адміністратор)."""
    device = crud.get_device_by_id(db, device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    auth.ensure_owner_or_roles(current_user, device.user_account_id, "admin")
    crud.delete_device(db, device)


# ==================== Exercises ====================
@router.post(
    "/exercises",
    response_model=schemas.ExerciseResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Exercises"],
)
def create_exercise(
    data: schemas.ExerciseCreate,
    db: Session = Depends(get_db),
    _: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Створення нової вправи у довіднику (лише адміністратор)."""
    try:
        return crud.create_exercise(db, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.get(
    "/exercises",
    response_model=list[schemas.ExerciseResponse],
    tags=["Exercises"],
)
def list_exercises(
    db: Session = Depends(get_db),
    _: models.UserAccount = Depends(auth.require_roles("athlete", "trainer", "admin")),
):
    """Перегляд довідника вправ (спортсмен, тренер, адміністратор)."""
    return crud.get_exercises(db)


@router.patch(
    "/exercises/{exercise_id}",
    response_model=schemas.ExerciseResponse,
    tags=["Exercises"],
)
def update_exercise(
    exercise_id: int,
    data: schemas.ExerciseUpdate,
    db: Session = Depends(get_db),
    _: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Редагування вправи в довіднику (лише адміністратор)."""
    exercise = crud.get_exercise_by_id(db, exercise_id)
    if not exercise:
        raise HTTPException(status_code=404, detail="Exercise not found")
    try:
        return crud.update_exercise(db, exercise, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.delete(
    "/exercises/{exercise_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Exercises"],
)
def delete_exercise(
    exercise_id: int,
    db: Session = Depends(get_db),
    _: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Видалення вправи з урахуванням обмеження ON DELETE RESTRICT."""
    exercise = crud.get_exercise_by_id(db, exercise_id)
    if not exercise:
        raise HTTPException(status_code=404, detail="Exercise not found")
    try:
        crud.delete_exercise(db, exercise)
    except IntegrityError as err:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Неможливо видалити вправу, оскільки на неї посилаються підходи (ON DELETE RESTRICT).",
        ) from err


# ==================== Training Plans ====================
@router.post(
    "/training-plans",
    response_model=schemas.TrainingPlanResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Training Plans"],
)
def create_training_plan(
    data: schemas.TrainingPlanCreate,
    db: Session = Depends(get_db),
    _: models.UserAccount = Depends(auth.require_roles("trainer")),
):
    """Створення тренувального плану (лише тренер)."""
    try:
        return crud.create_training_plan(db, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.get(
    "/training-plans",
    response_model=list[schemas.TrainingPlanResponse],
    tags=["Training Plans"],
)
def list_training_plans(
    athlete_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Перегляд тренувальних планів (спортсмен бачить лише свої)."""
    effective_athlete = (
        current_user.user_account_id
        if auth.extract_role_value(current_user) == "athlete"
        else athlete_id
    )
    return crud.get_training_plans(db, athlete_id=effective_athlete)


@router.patch(
    "/training-plans/{plan_id}",
    response_model=schemas.TrainingPlanResponse,
    tags=["Training Plans"],
)
def update_training_plan(
    plan_id: int,
    data: schemas.TrainingPlanUpdate,
    db: Session = Depends(get_db),
    _: models.UserAccount = Depends(auth.require_roles("trainer")),
):
    """Оновлення тренувального плану (лише тренер)."""
    plan = crud.get_training_plan_by_id(db, plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Training plan not found")
    try:
        return crud.update_training_plan(db, plan, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.delete(
    "/training-plans/{plan_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Training Plans"],
)
def delete_training_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    _: models.UserAccount = Depends(auth.require_roles("trainer", "admin")),
):
    """Видалення тренувального плану (тренер або адміністратор)."""
    plan = crud.get_training_plan_by_id(db, plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Training plan not found")
    crud.delete_training_plan(db, plan)


# ==================== Workouts ====================
@router.post(
    "/workouts",
    response_model=schemas.WorkoutResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Workouts"],
)
def create_workout(
    data: schemas.WorkoutCreate,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.require_roles("athlete")),
):
    """Створення тренування спортсменом (лише для власного профілю)."""
    if data.athlete_id != current_user.user_account_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Athlete can create workouts only for themselves",
        )
    try:
        return crud.create_workout(db, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.get(
    "/workouts",
    response_model=list[schemas.WorkoutResponse],
    tags=["Workouts"],
)
def list_workouts(
    athlete_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Перелік тренувань (спортсмен бачить лише свої)."""
    effective_athlete = (
        current_user.user_account_id
        if auth.extract_role_value(current_user) == "athlete"
        else athlete_id
    )
    return crud.get_workouts(db, athlete_id=effective_athlete)


@router.get(
    "/workouts/{workout_id}",
    response_model=schemas.WorkoutResponse,
    tags=["Workouts"],
)
def get_workout(
    workout_id: int,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Отримання деталей тренування (власник, тренер або адміністратор)."""
    workout = crud.get_workout_by_id(db, workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "trainer", "admin")
    return workout


@router.patch(
    "/workouts/{workout_id}",
    response_model=schemas.WorkoutResponse,
    tags=["Workouts"],
)
def update_workout(
    workout_id: int,
    data: schemas.WorkoutUpdate,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.require_roles("athlete", "trainer")),
):
    """Оновлення тренування (власник-спортсмен або тренер)."""
    workout = crud.get_workout_by_id(db, workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "trainer")
    try:
        return crud.update_workout(db, workout, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.delete(
    "/workouts/{workout_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Workouts"],
)
def delete_workout(
    workout_id: int,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.require_roles("athlete", "admin")),
):
    """Видалення тренування (власник-спортсмен або адміністратор)."""
    workout = crud.get_workout_by_id(db, workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "admin")
    crud.delete_workout(db, workout)


# ==================== Exercise Sets ====================
@router.post(
    "/exercise-sets",
    response_model=schemas.ExerciseSetResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Exercise Sets"],
)
def create_exercise_set(
    data: schemas.ExerciseSetCreate,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.require_roles("athlete")),
):
    """Створення підходу у власному тренуванні (лише спортсмен)."""
    workout = crud.get_workout_by_id(db, data.workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
    auth.ensure_owner_or_roles(current_user, workout.athlete_id)
    try:
        return crud.create_exercise_set(db, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.get(
    "/workouts/{workout_id}/sets",
    response_model=list[schemas.ExerciseSetResponse],
    tags=["Exercise Sets"],
)
def list_sets_for_workout(
    workout_id: int,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Список підходів тренування (власник, тренер або адміністратор)."""
    workout = crud.get_workout_by_id(db, workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "trainer", "admin")
    return crud.get_sets_by_workout(db, workout_id)


@router.patch(
    "/exercise-sets/{set_id}",
    response_model=schemas.ExerciseSetResponse,
    tags=["Exercise Sets"],
)
def update_exercise_set(
    set_id: int,
    data: schemas.ExerciseSetUpdate,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.require_roles("athlete", "trainer")),
):
    """Оновлення або корекція підходу (власник-спортсмен або тренер)."""
    exercise_set = crud.get_exercise_set_by_id(db, set_id)
    if not exercise_set:
        raise HTTPException(status_code=404, detail="Exercise set not found")
    workout = crud.get_workout_by_id(db, exercise_set.workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "trainer")
    try:
        return crud.update_exercise_set(db, exercise_set, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.delete(
    "/exercise-sets/{set_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Exercise Sets"],
)
def delete_exercise_set(
    set_id: int,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.require_roles("athlete", "admin")),
):
    """Видалення підходу (власник-спортсмен або адміністратор)."""
    exercise_set = crud.get_exercise_set_by_id(db, set_id)
    if not exercise_set:
        raise HTTPException(status_code=404, detail="Exercise set not found")
    workout = crud.get_workout_by_id(db, exercise_set.workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "admin")
    crud.delete_exercise_set(db, exercise_set)


# ==================== IoT Telemetry (ESP32) ====================
@router.get(
    "/iot/config",
    response_model=schemas.DeviceResponse,
    tags=["IoT (ESP32)"],
)
def get_iot_device_config(
    current_device: models.Device = Depends(auth.get_current_device),
):
    """Отримання конфігурації та калібрувальних зміщень IoT-пристрою за X-Device-API-Key."""
    return current_device


@router.post(
    "/iot/imu-samples",
    response_model=list[schemas.ImuSampleResponse],
    status_code=status.HTTP_201_CREATED,
    tags=["IoT (ESP32)"],
)
def upload_imu_samples(
    data: schemas.ImuBatchCreate,
    db: Session = Depends(get_db),
    _: models.Device = Depends(auth.get_current_device),
):
    """Пакетне завантаження сирих IMU-замірів з пристрою ESP32 за X-Device-API-Key."""
    max_batch = admin_service.get_setting_value("max_imu_batch_size", 5000)
    if isinstance(max_batch, int) and max_batch > 0 and len(data.samples) > max_batch:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Розмір пакету IMU-замірів ({len(data.samples)}) перевищує "
                f"максимально дозволений ліміт ({max_batch})."
            ),
        )
    try:
        return crud.create_imu_samples_batch(db, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.get(
    "/exercise-sets/{set_id}/imu-samples",
    response_model=list[schemas.ImuSampleResponse],
    tags=["IoT (ESP32)"],
)
def list_imu_samples(
    set_id: int,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Перегляд IMU-замірів підходу (власник, тренер або адміністратор)."""
    exercise_set = crud.get_exercise_set_by_id(db, set_id)
    if not exercise_set:
        raise HTTPException(status_code=404, detail="Exercise set not found")
    workout = crud.get_workout_by_id(db, exercise_set.workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "trainer", "admin")
    return crud.get_imu_samples_by_set(db, set_id)


# ==================== LLM Explanations ====================
@router.post(
    "/llm-explanations",
    response_model=schemas.LlmExplanationResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["LLM Explanations"],
)
def create_llm_explanation(
    data: schemas.LlmExplanationCreate,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Ручне створення текстового пояснення тренування."""
    workout = crud.get_workout_by_id(db, data.workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "trainer", "admin")
    try:
        return crud.create_llm_explanation(db, data)
    except IntegrityError as err:
        _handle_integrity_error(err)


@router.get(
    "/workouts/{workout_id}/explanations",
    response_model=list[schemas.LlmExplanationResponse],
    tags=["LLM Explanations"],
)
def list_explanations_for_workout(
    workout_id: int,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Список пояснень для тренування (власник-спортсмен, тренер, адміністратор)."""
    workout = crud.get_workout_by_id(db, workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "trainer", "admin")
    return crud.get_explanations_by_workout(db, workout_id)


@router.delete(
    "/llm-explanations/{explanation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["LLM Explanations"],
)
def delete_llm_explanation(
    explanation_id: int,
    db: Session = Depends(get_db),
    _: models.UserAccount = Depends(auth.require_roles("admin")),
):
    """Видалення пояснення (лише адміністратор)."""
    explanation = crud.get_llm_explanation_by_id(db, explanation_id)
    if not explanation:
        raise HTTPException(status_code=404, detail="LLM explanation not found")
    crud.delete_llm_explanation(db, explanation)
