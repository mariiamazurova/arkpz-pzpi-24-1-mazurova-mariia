import os
from collections import defaultdict
from typing import Any, Optional

from dotenv import load_dotenv
from google import genai
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import models
from services import admin_service, localization

load_dotenv()


def _effective_set_values(s: models.ExerciseSet) -> tuple[float, int, float]:
    """Повертає ефективні вагу (кг), кількість повторень та тоннаж (кг) з урахуванням корекції."""
    weight_kg = (
        float(s.corrected_weight_kg)
        if s.is_corrected and s.corrected_weight_kg is not None
        else float(s.weight_kg)
    )
    reps = (
        int(s.corrected_reps)
        if s.is_corrected and s.corrected_reps is not None
        else int(s.reps_count)
    )
    tonnage_kg = round(weight_kg * reps, 2)
    return weight_kg, reps, tonnage_kg


def _aggregate_exercises(
    sets: list[models.ExerciseSet],
    exercises_map: dict[int, models.Exercise],
    locale: str,
    weight_unit: str,
) -> list[dict[str, Any]]:
    """Агрегує підходи тренування в розрізі вправ із локалізацією назв та одиниць маси."""
    grouped: dict[int, list[models.ExerciseSet]] = defaultdict(list)
    for s in sets:
        grouped[s.exercise_id].append(s)

    result: list[dict[str, Any]] = []
    for ex_id, ex_sets in grouped.items():
        ex = exercises_map.get(ex_id)
        ex_name = (
            localization.get_localized_exercise_name(ex.name_uk, ex.name_en, locale)
            if ex
            else f"Exercise #{ex_id}"
        )

        total_reps = 0
        total_tonnage_kg = 0.0
        tempos = []
        stabilities = []
        deviations = []

        for s in ex_sets:
            _, reps, tonnage_kg = _effective_set_values(s)
            total_reps += reps
            total_tonnage_kg += tonnage_kg
            if s.avg_tempo_sec is not None:
                tempos.append(float(s.avg_tempo_sec))
            if s.amplitude_stability is not None:
                stabilities.append(float(s.amplitude_stability))
            if s.technique_deviation is not None:
                deviations.append(float(s.technique_deviation))

        result.append(
            {
                "exercise_id": ex_id,
                "exercise_name": ex_name,
                "sets_count": len(ex_sets),
                "total_reps": total_reps,
                "total_tonnage_kg": round(total_tonnage_kg, 2),
                "total_tonnage": localization.convert_weight(total_tonnage_kg, weight_unit),
                "avg_tempo_sec": round(sum(tempos) / len(tempos), 3) if tempos else None,
                "avg_amplitude_stability": (
                    round(sum(stabilities) / len(stabilities), 4) if stabilities else None
                ),
                "avg_technique_deviation": (
                    round(sum(deviations) / len(deviations), 4) if deviations else None
                ),
            }
        )

    result.sort(key=lambda item: localization.ukrainian_sort_key(item["exercise_name"]))
    return result


def build_workout_summary(
    db: Session,
    workout: models.Workout,
    viewer: models.UserAccount,
) -> dict[str, Any]:
    """Формує локалізовану зведену аналітику за конкретним тренуванням."""
    locale = localization.normalize_locale(viewer.locale)
    weight_unit = viewer.weight_unit if viewer.weight_unit in ("kg", "lbs") else "kg"
    tz_name = viewer.timezone or "UTC"

    sets = (
        db.query(models.ExerciseSet)
        .filter(models.ExerciseSet.workout_id == workout.workout_id)
        .order_by(models.ExerciseSet.set_order.asc())
        .all()
    )
    ex_ids = list({s.exercise_id for s in sets})
    exercises = (
        db.query(models.Exercise).filter(models.Exercise.exercise_id.in_(ex_ids)).all()
        if ex_ids
        else []
    )
    exercises_map = {ex.exercise_id: ex for ex in exercises}

    per_exercise = _aggregate_exercises(sets, exercises_map, locale, weight_unit)

    total_reps = sum(item["total_reps"] for item in per_exercise)
    total_tonnage_kg = round(sum(item["total_tonnage_kg"] for item in per_exercise), 2)
    all_stabilities = [
        float(s.amplitude_stability) for s in sets if s.amplitude_stability is not None
    ]
    all_deviations = [
        float(s.technique_deviation) for s in sets if s.technique_deviation is not None
    ]

    return {
        "workout_id": workout.workout_id,
        "athlete_id": workout.athlete_id,
        "status": workout.status,
        "locale": locale,
        "text_direction": localization.TEXT_DIRECTION,
        "weight_unit": weight_unit,
        "timezone": tz_name,
        "started_at_local": localization.format_datetime_localized(
            workout.started_at_utc, locale, tz_name
        ),
        "ended_at_local": localization.format_datetime_localized(
            workout.ended_at_utc, locale, tz_name
        ),
        "total_sets": len(sets),
        "total_reps": total_reps,
        "total_tonnage_kg": total_tonnage_kg,
        "total_tonnage": localization.convert_weight(total_tonnage_kg, weight_unit),
        "avg_amplitude_stability": (
            round(sum(all_stabilities) / len(all_stabilities), 4)
            if all_stabilities
            else None
        ),
        "avg_technique_deviation": (
            round(sum(all_deviations) / len(all_deviations), 4)
            if all_deviations
            else None
        ),
        "exercises": per_exercise,
    }


def _find_previous_comparable_workout(
    db: Session,
    workout: models.Workout,
    current_exercise_ids: set[int],
) -> Optional[models.Workout]:
    """Знаходить попереднє тренування того ж атлета, що має спільні вправи."""
    if not current_exercise_ids:
        return None

    candidates = (
        db.query(models.Workout)
        .filter(
            models.Workout.athlete_id == workout.athlete_id,
            models.Workout.workout_id != workout.workout_id,
            models.Workout.started_at_utc < workout.started_at_utc,
            models.Workout.status != "cancelled",
        )
        .order_by(models.Workout.started_at_utc.desc())
        .all()
    )

    # Пріоритет завершеним тренуванням, потім будь-яким попереднім зі спільними вправами
    completed_first = sorted(
        candidates,
        key=lambda w: (0 if w.status == "completed" else 1),
    )

    for candidate in completed_first:
        cand_ex_ids = {
            row[0]
            for row in db.query(models.ExerciseSet.exercise_id)
            .filter(models.ExerciseSet.workout_id == candidate.workout_id)
            .all()
        }
        if current_exercise_ids.intersection(cand_ex_ids):
            return candidate
    return None


def compare_workout_with_previous(
    db: Session,
    workout: models.Workout,
    viewer: models.UserAccount,
) -> dict[str, Any]:
    """Порівнює поточне тренування з попереднім аналогічним і обчислює дельти ΔV%, ΔT, ΔS."""
    current_summary = build_workout_summary(db, workout, viewer)
    curr_ex_map = {ex["exercise_id"]: ex for ex in current_summary["exercises"]}

    prev_workout = _find_previous_comparable_workout(
        db, workout, set(curr_ex_map.keys())
    )
    if prev_workout is None:
        return {
            "workout_id": workout.workout_id,
            "compared_workout_id": None,
            "locale": current_summary["locale"],
            "text_direction": localization.TEXT_DIRECTION,
            "weight_unit": current_summary["weight_unit"],
            "current_summary": current_summary,
            "deltas": [],
        }

    prev_summary = build_workout_summary(db, prev_workout, viewer)
    prev_ex_map = {ex["exercise_id"]: ex for ex in prev_summary["exercises"]}

    deltas: list[dict[str, Any]] = []
    for ex_id, curr_ex in curr_ex_map.items():
        if ex_id not in prev_ex_map:
            continue
        prev_ex = prev_ex_map[ex_id]

        prev_v = prev_ex["total_tonnage_kg"]
        curr_v = curr_ex["total_tonnage_kg"]
        delta_v_pct = (
            round(((curr_v - prev_v) / prev_v) * 100.0, 2) if prev_v > 0 else None
        )

        curr_t = curr_ex["avg_tempo_sec"]
        prev_t = prev_ex["avg_tempo_sec"]
        delta_t_sec = (
            round(curr_t - prev_t, 3)
            if curr_t is not None and prev_t is not None
            else None
        )

        curr_s = curr_ex["avg_amplitude_stability"]
        prev_s = prev_ex["avg_amplitude_stability"]
        delta_s = (
            round(curr_s - prev_s, 4)
            if curr_s is not None and prev_s is not None
            else None
        )

        deltas.append(
            {
                "exercise_id": ex_id,
                "exercise_name": curr_ex["exercise_name"],
                "current_tonnage": curr_ex["total_tonnage"],
                "previous_tonnage": prev_ex["total_tonnage"],
                "tonnage_delta_pct": delta_v_pct,
                "tempo_delta_sec": delta_t_sec,
                "stability_delta": delta_s,
            }
        )

    return {
        "workout_id": workout.workout_id,
        "compared_workout_id": prev_workout.workout_id,
        "locale": current_summary["locale"],
        "text_direction": localization.TEXT_DIRECTION,
        "weight_unit": current_summary["weight_unit"],
        "current_summary": current_summary,
        "deltas": deltas,
    }


def _build_fallback_explanation(comparison: dict[str, Any], locale: str) -> str:
    """Детермінований шаблонний генератор аналітичного пояснення без звернення до LLM."""
    summary = comparison["current_summary"]
    unit = summary["weight_unit"]
    tonnage = summary["total_tonnage"]
    reps = summary["total_reps"]
    sets_count = summary["total_sets"]
    stab = summary["avg_amplitude_stability"]
    dev = summary["avg_technique_deviation"]
    deltas = comparison["deltas"]

    if locale == "en-US":
        lines = [
            f"Workout #{summary['workout_id']} summary: {sets_count} sets, {reps} reps, "
            f"total tonnage {tonnage} {unit}."
        ]
        if stab is not None:
            lines.append(f"Average amplitude stability: {stab:.2f} (0-1 scale).")
        if dev is not None:
            lines.append(f"Average technique deviation: {dev:.2f} (lower is cleaner).")
        if deltas:
            lines.append(
                f"Comparison with workout #{comparison['compared_workout_id']}:"
            )
            for d in deltas:
                v_str = f"{d['tonnage_delta_pct']:+.1f}%" if d["tonnage_delta_pct"] is not None else "n/a"
                t_str = f"{d['tempo_delta_sec']:+.2f}s" if d["tempo_delta_sec"] is not None else "n/a"
                s_str = f"{d['stability_delta']:+.3f}" if d["stability_delta"] is not None else "n/a"
                lines.append(
                    f"- {d['exercise_name']}: volume {v_str}, tempo {t_str}, stability {s_str}."
                )
        else:
            lines.append("No previous comparable workout was found for delta calculation.")
        lines.append("Note: This is automated biomechanical feedback, not medical advice.")
        return "\n".join(lines)

    lines = [
        f"Підсумок тренування №{summary['workout_id']}: {sets_count} підходів, {reps} повторень, "
        f"загальний тоннаж {tonnage} {unit}."
    ]
    if stab is not None:
        lines.append(f"Середня стабільність амплітуди: {stab:.2f} (за шкалою 0–1).")
    if dev is not None:
        lines.append(f"Середнє відхилення техніки: {dev:.2f} (менше — стабільніше виконання).")
    if deltas:
        lines.append(
            f"Порівняння з попереднім тренуванням №{comparison['compared_workout_id']}:"
        )
        for d in deltas:
            v_str = f"{d['tonnage_delta_pct']:+.1f}%" if d["tonnage_delta_pct"] is not None else "н/д"
            t_str = f"{d['tempo_delta_sec']:+.2f} с" if d["tempo_delta_sec"] is not None else "н/д"
            s_str = f"{d['stability_delta']:+.3f}" if d["stability_delta"] is not None else "н/д"
            lines.append(
                f"- {d['exercise_name']}: обсяг ΔV={v_str}, темп ΔT={t_str}, стабільність ΔS={s_str}."
            )
    else:
        lines.append("Попереднього тренування зі спільними вправами для порівняння не знайдено.")
    lines.append("Примітка: це автоматизований біомеханічний аналіз, а не медична рекомендація.")
    return "\n".join(lines)


def _build_gemini_prompt(comparison: dict[str, Any], locale: str) -> str:
    """Формує промпт для Google Gemini API з числовими метриками та обмеженнями."""
    lang_instruction = (
        "Відповідай українською мовою (uk-UA)."
        if locale == "uk-UA"
        else "Respond in English (en-US)."
    )
    summary = comparison["current_summary"]
    return (
        f"{lang_instruction} "
        "Ти — асистент біомеханічного аналізу силових тренувань у системі «Sarkon». "
        "Не став медичних діагнозів і не призначай лікування. "
        "Опирайся виключно на наведені числові метрики та дельти, сформуй стислий (4-6 речень) "
        "практичний висновок для спортсмена.\n\n"
        f"Дані тренування: {summary}\n"
        f"Дельти порівняно з попереднім тренуванням #{comparison['compared_workout_id']}: "
        f"{comparison['deltas']}"
    )


def generate_workout_explanation(
    db: Session,
    workout: models.Workout,
    viewer: models.UserAccount,
    ip_address: Optional[str] = None,
) -> dict[str, Any]:
    """
    Генерує текстове пояснення тренування через Google Gemini API (якщо увімкнено і є ключ)
    або через детермінований шаблонний fallback, зберігає його в llm_explanation
    та логує подію в storage/audit.jsonl.
    """
    comparison = compare_workout_with_previous(db, workout, viewer)
    locale = comparison["locale"]

    gemini_enabled = bool(admin_service.get_setting_value("gemini_enabled", True))
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"

    generation_mode = "fallback"
    explanation_text = ""

    if gemini_enabled and api_key:
        try:
            client = genai.Client(api_key=api_key)
            prompt = _build_gemini_prompt(comparison, locale)
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
            )
            candidate_text = getattr(response, "text", None)
            if candidate_text and candidate_text.strip():
                explanation_text = candidate_text.strip()
                generation_mode = "gemini"
        except Exception:
            generation_mode = "fallback"

    if not explanation_text:
        explanation_text = _build_fallback_explanation(comparison, locale)
        generation_mode = "fallback"

    record = models.LlmExplanation(
        workout_id=workout.workout_id,
        compared_workout_id=comparison["compared_workout_id"],
        locale=locale,
        explanation_text=explanation_text,
    )
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
    except SQLAlchemyError:
        db.rollback()
        raise

    admin_service.write_audit_event(
        action="EXPLANATION_GENERATED",
        entity_type="llm_explanation",
        entity_id=record.llm_explanation_id,
        actor_user_id=viewer.user_account_id,
        details={
            "workout_id": workout.workout_id,
            "compared_workout_id": comparison["compared_workout_id"],
            "generation_mode": generation_mode,
            "locale": locale,
        },
        ip_address=ip_address,
    )

    return {
        "llm_explanation_id": record.llm_explanation_id,
        "workout_id": record.workout_id,
        "compared_workout_id": record.compared_workout_id,
        "locale": record.locale,
        "text_direction": localization.TEXT_DIRECTION,
        "explanation_text": record.explanation_text,
        "created_at_utc": record.created_at_utc,
        "generation_mode": generation_mode,
    }
