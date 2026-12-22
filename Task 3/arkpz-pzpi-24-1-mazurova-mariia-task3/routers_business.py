from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

import auth
import crud
import models
import schemas
from database import get_db
from services import admin_service, analytics, imu_math, localization

router = APIRouter()


def _client_ip(request: Request) -> Optional[str]:
    """Безпечно отримує IP-адресу клієнта з HTTP-запиту."""
    return request.client.host if request.client else None


# ==================== Аналіз IMU та корекція підходів ====================
@router.post(
    "/exercise-sets/{set_id}/analyze-imu",
    response_model=schemas.ImuAnalysisResponse,
    tags=["IMU & Analytics"],
)
def analyze_exercise_set_imu(
    set_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(auth.require_roles("athlete", "admin")),
):
    """Запускає 5-етапну математичну обробку IMU-замірів для вказаного підходу."""
    exercise_set = crud.get_exercise_set_by_id(db, set_id)
    if not exercise_set:
        raise HTTPException(status_code=404, detail="Exercise set not found")

    workout = crud.get_workout_by_id(db, exercise_set.workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")

    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "admin")

    samples = crud.get_imu_samples_by_set(db, set_id)
    device = crud.get_device_by_id(db, workout.device_id) if workout.device_id else None

    try:
        metrics = imu_math.analyze_and_save_exercise_set(
            db=db,
            exercise_set=exercise_set,
            device=device,
            samples=samples,
        )
    except imu_math.ImuAnalysisError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    admin_service.write_audit_event(
        action="IMU_ANALYZED",
        entity_type="exercise_set",
        entity_id=set_id,
        actor_user_id=current_user.user_account_id,
        details={"reps_count": metrics["reps_count"], "tonnage_kg": metrics["tonnage_kg"]},
        ip_address=_client_ip(request),
    )

    return schemas.ImuAnalysisResponse(
        exercise_set_id=exercise_set.exercise_set_id,
        active_samples_count=metrics["active_samples_count"],
        total_samples_count=metrics["total_samples_count"],
        sampling_rate_hz=metrics["sampling_rate_hz"],
        reps_count=exercise_set.reps_count,
        avg_tempo_sec=exercise_set.avg_tempo_sec,
        amplitude_stability=exercise_set.amplitude_stability,
        technique_deviation=exercise_set.technique_deviation,
        tonnage_kg=exercise_set.tonnage_kg,
        is_corrected=exercise_set.is_corrected,
    )


@router.patch(
    "/exercise-sets/{set_id}/correct",
    response_model=schemas.ExerciseSetResponse,
    tags=["IMU & Analytics"],
)
def correct_exercise_set(
    set_id: int,
    data: schemas.ExerciseSetCorrectRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Ручне коригування кількості повторень або ваги підходу з перерахунком тоннажу."""
    exercise_set = crud.get_exercise_set_by_id(db, set_id)
    if not exercise_set:
        raise HTTPException(status_code=404, detail="Exercise set not found")

    workout = crud.get_workout_by_id(db, exercise_set.workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")

    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "trainer", "admin")

    if (
        data.is_corrected
        and data.corrected_reps is None
        and data.corrected_weight_kg is None
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Вкажіть corrected_reps або corrected_weight_kg для корекції.",
        )

    update_payload = schemas.ExerciseSetUpdate(
        is_corrected=data.is_corrected,
        corrected_reps=data.corrected_reps,
        corrected_weight_kg=data.corrected_weight_kg,
    )
    updated = crud.update_exercise_set(db, exercise_set, update_payload)

    admin_service.write_audit_event(
        action="EXERCISE_SET_CORRECTED",
        entity_type="exercise_set",
        entity_id=set_id,
        actor_user_id=current_user.user_account_id,
        details={
            "is_corrected": updated.is_corrected,
            "corrected_reps": updated.corrected_reps,
            "corrected_weight_kg": updated.corrected_weight_kg,
            "tonnage_kg": updated.tonnage_kg,
        },
        ip_address=_client_ip(request),
    )
    return updated


# ==================== Агрегована аналітика та LLM ====================
@router.get(
    "/analytics/workouts/{workout_id}/summary",
    response_model=schemas.WorkoutSummaryResponse,
    tags=["IMU & Analytics"],
)
def get_workout_summary(
    workout_id: int,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Повертає локалізовану зведену аналітику за тренуванням."""
    workout = crud.get_workout_by_id(db, workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")

    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "trainer", "admin")
    return analytics.build_workout_summary(db, workout, current_user)


@router.get(
    "/analytics/workouts/{workout_id}/compare",
    response_model=schemas.WorkoutCompareResponse,
    tags=["IMU & Analytics"],
)
def compare_workout(
    workout_id: int,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Порівнює тренування з попереднім аналогічним і розраховує дельти ΔV%, ΔT, ΔS."""
    workout = crud.get_workout_by_id(db, workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")

    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "trainer", "admin")
    return analytics.compare_workout_with_previous(db, workout, current_user)


@router.post(
    "/analytics/workouts/{workout_id}/explain",
    response_model=schemas.WorkoutExplainResponse,
    tags=["IMU & Analytics"],
)
def explain_workout(
    workout_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Генерує аналітичне пояснення тренування через Google Gemini або шаблонний fallback."""
    workout = crud.get_workout_by_id(db, workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")

    auth.ensure_owner_or_roles(current_user, workout.athlete_id, "trainer", "admin")
    return analytics.generate_workout_explanation(
        db=db,
        workout=workout,
        viewer=current_user,
        ip_address=_client_ip(request),
    )


# ==================== Локалізація ====================
@router.get(
    "/localization/exercises",
    response_model=schemas.LocalizedExercisesResponse,
    tags=["Localization"],
)
def get_localized_exercises(
    locale: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Повертає довідник вправ із локалізованими назвами та коректним українським сортуванням."""
    if locale is not None and locale not in localization.SUPPORTED_LOCALES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Непідтримувана локаль '{locale}'. Дозволено: {localization.SUPPORTED_LOCALES}",
        )
    target_locale = localization.normalize_locale(locale or current_user.locale)

    exercises = crud.get_exercises(db)
    items = []
    for ex in exercises:
        localized_name = localization.get_localized_exercise_name(
            ex.name_uk, ex.name_en, target_locale
        )
        items.append(
            schemas.LocalizedExerciseItem(
                exercise_id=ex.exercise_id,
                name=localized_name,
                name_uk=ex.name_uk,
                name_en=ex.name_en,
                muscle_group=ex.muscle_group,
                movement_type=ex.movement_type,
            )
        )

    items.sort(key=lambda item: localization.ukrainian_sort_key(item.name))
    return schemas.LocalizedExercisesResponse(
        locale=target_locale,
        text_direction=localization.TEXT_DIRECTION,
        items=items,
    )


@router.get(
    "/localization/profile-summary",
    response_model=schemas.LocalizedProfileSummaryResponse,
    tags=["Localization"],
)
def get_localized_profile_summary(
    current_user: models.UserAccount = Depends(
        auth.require_roles("athlete", "trainer", "admin")
    ),
):
    """Повертає локалізований профіль користувача (час у часовому поясі та одиниці маси)."""
    loc = localization.normalize_locale(current_user.locale)
    unit = current_user.weight_unit if current_user.weight_unit in ("kg", "lbs") else "kg"
    return schemas.LocalizedProfileSummaryResponse(
        user_account_id=current_user.user_account_id,
        email=current_user.email,
        full_name=current_user.full_name,
        user_role=auth.extract_role_value(current_user),
        locale=loc,
        text_direction=localization.TEXT_DIRECTION,
        weight_unit=unit,
        timezone=current_user.timezone,
        created_at_local=localization.format_datetime_localized(
            current_user.created_at_utc, loc, current_user.timezone
        ),
        example_weight_100kg_converted=localization.convert_weight(100.0, unit),
    )
