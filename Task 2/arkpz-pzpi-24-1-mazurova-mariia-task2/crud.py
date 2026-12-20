from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import auth
import models
import schemas


def _commit_with_rollback(db: Session, instance=None):
    try:
        db.commit()
        if instance is not None:
            db.refresh(instance)
        return instance
    except SQLAlchemyError:
        db.rollback()
        raise


# --- UserAccount CRUD ---
def get_user_by_email(db: Session, email: str) -> Optional[models.UserAccount]:
    return (
        db.query(models.UserAccount)
        .filter(models.UserAccount.email == email)
        .first()
    )


def get_user_by_id(db: Session, user_id: int) -> Optional[models.UserAccount]:
    return db.get(models.UserAccount, user_id)


def get_users(db: Session, skip: int = 0, limit: int = 50) -> list[models.UserAccount]:
    return db.query(models.UserAccount).offset(skip).limit(limit).all()


def create_user(db: Session, data: schemas.UserCreate) -> models.UserAccount:
    user = models.UserAccount(
        email=data.email,
        password_hash=auth.hash_password(data.password),
        full_name=data.full_name,
        user_role=data.user_role,
        locale=data.locale,
        weight_unit=data.weight_unit,
        timezone=data.timezone,
        gdpr_consent=data.gdpr_consent,
    )
    db.add(user)
    return _commit_with_rollback(db, user)


def update_user(
    db: Session, user: models.UserAccount, data: schemas.UserUpdate
) -> models.UserAccount:
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    return _commit_with_rollback(db, user)


def delete_user(db: Session, user: models.UserAccount) -> None:
    db.delete(user)
    _commit_with_rollback(db)


# --- Device CRUD ---
def create_device(
    db: Session, owner_id: int, data: schemas.DeviceCreate
) -> tuple[models.Device, str]:
    raw_key, key_hash = auth.generate_device_api_key()
    device = models.Device(
        user_account_id=owner_id,
        device_uid=data.device_uid,
        api_key_hash=key_hash,
        sampling_rate_hz=data.sampling_rate_hz,
        offset_ax=data.offset_ax,
        offset_ay=data.offset_ay,
        offset_az=data.offset_az,
        offset_gx=data.offset_gx,
        offset_gy=data.offset_gy,
        offset_gz=data.offset_gz,
    )
    db.add(device)
    saved_device = _commit_with_rollback(db, device)
    return saved_device, raw_key


def get_devices(db: Session, owner_id: Optional[int] = None) -> list[models.Device]:
    query = db.query(models.Device)
    if owner_id is not None:
        query = query.filter(models.Device.user_account_id == owner_id)
    return query.all()


def get_device_by_id(db: Session, device_id: int) -> Optional[models.Device]:
    return db.get(models.Device, device_id)


def update_device(
    db: Session, device: models.Device, data: schemas.DeviceUpdate
) -> models.Device:
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(device, field, value)
    return _commit_with_rollback(db, device)


def delete_device(db: Session, device: models.Device) -> None:
    db.delete(device)
    _commit_with_rollback(db)


# --- Exercise CRUD ---
def create_exercise(db: Session, data: schemas.ExerciseCreate) -> models.Exercise:
    exercise = models.Exercise(**data.model_dump())
    db.add(exercise)
    return _commit_with_rollback(db, exercise)


def get_exercises(db: Session) -> list[models.Exercise]:
    return db.query(models.Exercise).order_by(models.Exercise.exercise_id).all()


def get_exercise_by_id(db: Session, exercise_id: int) -> Optional[models.Exercise]:
    return db.get(models.Exercise, exercise_id)


def update_exercise(
    db: Session, exercise: models.Exercise, data: schemas.ExerciseUpdate
) -> models.Exercise:
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(exercise, field, value)
    return _commit_with_rollback(db, exercise)


def delete_exercise(db: Session, exercise: models.Exercise) -> None:
    db.delete(exercise)
    _commit_with_rollback(db)


# --- TrainingPlan CRUD ---
def create_training_plan(
    db: Session, data: schemas.TrainingPlanCreate
) -> models.TrainingPlan:
    plan = models.TrainingPlan(**data.model_dump())
    db.add(plan)
    return _commit_with_rollback(db, plan)


def get_training_plans(
    db: Session, athlete_id: Optional[int] = None
) -> list[models.TrainingPlan]:
    query = db.query(models.TrainingPlan)
    if athlete_id is not None:
        query = query.filter(models.TrainingPlan.athlete_id == athlete_id)
    return query.all()


def get_training_plan_by_id(
    db: Session, plan_id: int
) -> Optional[models.TrainingPlan]:
    return db.get(models.TrainingPlan, plan_id)


def update_training_plan(
    db: Session, plan: models.TrainingPlan, data: schemas.TrainingPlanUpdate
) -> models.TrainingPlan:
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(plan, field, value)
    return _commit_with_rollback(db, plan)


def delete_training_plan(db: Session, plan: models.TrainingPlan) -> None:
    db.delete(plan)
    _commit_with_rollback(db)


# --- Workout CRUD ---
def create_workout(db: Session, data: schemas.WorkoutCreate) -> models.Workout:
    payload = data.model_dump()
    if payload["started_at_utc"] is None:
        payload["started_at_utc"] = datetime.now(timezone.utc)
    workout = models.Workout(**payload)
    db.add(workout)
    return _commit_with_rollback(db, workout)


def get_workouts(
    db: Session, athlete_id: Optional[int] = None
) -> list[models.Workout]:
    query = db.query(models.Workout)
    if athlete_id is not None:
        query = query.filter(models.Workout.athlete_id == athlete_id)
    return query.order_by(models.Workout.started_at_utc.desc()).all()


def get_workout_by_id(db: Session, workout_id: int) -> Optional[models.Workout]:
    return db.get(models.Workout, workout_id)


def update_workout(
    db: Session, workout: models.Workout, data: schemas.WorkoutUpdate
) -> models.Workout:
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(workout, field, value)
    return _commit_with_rollback(db, workout)


def delete_workout(db: Session, workout: models.Workout) -> None:
    db.delete(workout)
    _commit_with_rollback(db)


# --- ExerciseSet CRUD ---
def create_exercise_set(
    db: Session, data: schemas.ExerciseSetCreate
) -> models.ExerciseSet:
    payload = data.model_dump()
    if payload["tonnage_kg"] is None:
        payload["tonnage_kg"] = round(payload["weight_kg"] * payload["reps_count"], 2)
    exercise_set = models.ExerciseSet(**payload)
    db.add(exercise_set)
    return _commit_with_rollback(db, exercise_set)


def get_sets_by_workout(db: Session, workout_id: int) -> list[models.ExerciseSet]:
    return (
        db.query(models.ExerciseSet)
        .filter(models.ExerciseSet.workout_id == workout_id)
        .order_by(models.ExerciseSet.set_order.asc())
        .all()
    )


def get_exercise_set_by_id(
    db: Session, set_id: int
) -> Optional[models.ExerciseSet]:
    return db.get(models.ExerciseSet, set_id)


def update_exercise_set(
    db: Session, exercise_set: models.ExerciseSet, data: schemas.ExerciseSetUpdate
) -> models.ExerciseSet:
    updates = data.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(exercise_set, field, value)
    if "tonnage_kg" not in updates:
        effective_weight = (
            exercise_set.corrected_weight_kg
            if exercise_set.is_corrected
            and exercise_set.corrected_weight_kg is not None
            else exercise_set.weight_kg
        )
        effective_reps = (
            exercise_set.corrected_reps
            if exercise_set.is_corrected
            and exercise_set.corrected_reps is not None
            else exercise_set.reps_count
        )
        exercise_set.tonnage_kg = round(effective_weight * effective_reps, 2)
    return _commit_with_rollback(db, exercise_set)


def delete_exercise_set(db: Session, exercise_set: models.ExerciseSet) -> None:
    db.delete(exercise_set)
    _commit_with_rollback(db)


# --- ImuSample CRUD ---
def create_imu_samples_batch(
    db: Session, data: schemas.ImuBatchCreate
) -> list[models.ImuSample]:
    records = []
    for item in data.samples:
        sample = models.ImuSample(
            exercise_set_id=data.exercise_set_id,
            timestamp_utc=item.timestamp_utc or datetime.now(timezone.utc),
            ax=item.ax,
            ay=item.ay,
            az=item.az,
            gx=item.gx,
            gy=item.gy,
            gz=item.gz,
            has_contact=item.has_contact,
        )
        records.append(sample)
    try:
        db.add_all(records)
        db.commit()
        for record in records:
            db.refresh(record)
        return records
    except SQLAlchemyError:
        db.rollback()
        raise


def get_imu_samples_by_set(
    db: Session, exercise_set_id: int
) -> list[models.ImuSample]:
    return (
        db.query(models.ImuSample)
        .filter(models.ImuSample.exercise_set_id == exercise_set_id)
        .order_by(models.ImuSample.timestamp_utc.asc())
        .all()
    )


# --- LlmExplanation CRUD ---
def create_llm_explanation(
    db: Session, data: schemas.LlmExplanationCreate
) -> models.LlmExplanation:
    explanation = models.LlmExplanation(**data.model_dump())
    db.add(explanation)
    return _commit_with_rollback(db, explanation)


def get_explanations_by_workout(
    db: Session, workout_id: int
) -> list[models.LlmExplanation]:
    return (
        db.query(models.LlmExplanation)
        .filter(models.LlmExplanation.workout_id == workout_id)
        .order_by(models.LlmExplanation.created_at_utc.desc())
        .all()
    )


def get_llm_explanation_by_id(
    db: Session, explanation_id: int
) -> Optional[models.LlmExplanation]:
    return db.get(models.LlmExplanation, explanation_id)


def delete_llm_explanation(
    db: Session, explanation: models.LlmExplanation
) -> None:
    db.delete(explanation)
    _commit_with_rollback(db)