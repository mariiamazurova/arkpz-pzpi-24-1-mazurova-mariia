from typing import Optional, Sequence

import numpy as np
from scipy.signal import butter, filtfilt, find_peaks
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import models

GRAVITY_MS2 = 9.80665
MIN_ACTIVE_SAMPLES = 5
BUTTER_CUTOFF_HZ = 3.0
BUTTER_ORDER = 4
PEAK_PROMINENCE = 0.8
MIN_REP_INTERVAL_SEC = 0.8
OMEGA_NORM_DPS = 120.0


class ImuAnalysisError(ValueError):
    """Контрольована помилка математичної обробки IMU-сигналу."""


def _moving_average(signal: np.ndarray, window: int = 3) -> np.ndarray:
    """Резервне згладжування ковзним середнім з вікном w=3 для коротких масивів."""
    if len(signal) < window:
        return signal.copy()
    pad = window // 2
    padded = np.pad(signal, pad_width=pad, mode="edge")
    kernel = np.ones(window, dtype=float) / window
    return np.convolve(padded, kernel, mode="valid")


def compute_imu_metrics(
    samples: Sequence[models.ImuSample],
    device: Optional[models.Device] = None,
) -> dict:
    """
    Виконує 5-етапну математичну обробку сирих IMU-замірів:
    1) фільтрація записів з has_contact=False та віднімання зміщень калібрування;
    2) обчислення динамічного прискорення a_dyn та модуля кутової швидкості omega;
    3) згладжування фільтром Баттерворта 4-го порядку (або ковзним середнім);
    4) пошук піків повторень через find_peaks;
    5) розрахунок метрик темпу, стабільності амплітуди та відхилення техніки.
    """
    active_samples = [s for s in samples if getattr(s, "has_contact", True)]
    if len(active_samples) < MIN_ACTIVE_SAMPLES:
        raise ImuAnalysisError(
            f"Недостатньо активних IMU-замірів (has_contact=True): "
            f"отримано {len(active_samples)}, потрібно щонайменше {MIN_ACTIVE_SAMPLES}."
        )

    offset_ax = float(device.offset_ax) if device else 0.0
    offset_ay = float(device.offset_ay) if device else 0.0
    offset_az = float(device.offset_az) if device else 0.0
    offset_gx = float(device.offset_gx) if device else 0.0
    offset_gy = float(device.offset_gy) if device else 0.0
    offset_gz = float(device.offset_gz) if device else 0.0
    fs = float(device.sampling_rate_hz) if (device and device.sampling_rate_hz > 0) else 50.0

    # Етап 1: формування масивів та компенсація калібрувального зміщення
    ax = np.array([float(s.ax) - offset_ax for s in active_samples], dtype=float)
    ay = np.array([float(s.ay) - offset_ay for s in active_samples], dtype=float)
    az = np.array([float(s.az) - offset_az for s in active_samples], dtype=float)
    gx = np.array([float(s.gx) - offset_gx for s in active_samples], dtype=float)
    gy = np.array([float(s.gy) - offset_gy for s in active_samples], dtype=float)
    gz = np.array([float(s.gz) - offset_gz for s in active_samples], dtype=float)

    # Етап 2: динамічне прискорення та модуль кутової швидкості
    a_dyn = np.sqrt(ax**2 + ay**2 + az**2) - GRAVITY_MS2
    omega = np.sqrt(gx**2 + gy**2 + gz**2)

    # Етап 3: низькочастотна фільтрація (Баттерворт 4-го порядку або резервне вікно w=3)
    nyquist = fs / 2.0
    if len(a_dyn) > 15 and BUTTER_CUTOFF_HZ < nyquist:
        wn = BUTTER_CUTOFF_HZ / nyquist
        b, a = butter(BUTTER_ORDER, wn, btype="low")
        a_filtered = filtfilt(b, a, a_dyn)
    else:
        a_filtered = _moving_average(a_dyn, window=3)

    # Етап 4: пошук піків (повторень)
    min_distance = max(1, round(MIN_REP_INTERVAL_SEC * fs))
    peaks, _ = find_peaks(
        a_filtered,
        prominence=PEAK_PROMINENCE,
        distance=min_distance,
    )
    reps_count = int(len(peaks))

    # Етап 5: розрахунок біомеханічних метрик із захистом від ділення на нуль
    intervals = np.diff(peaks) / fs if reps_count > 1 else np.array([], dtype=float)
    avg_tempo_sec = (
        round(float(np.mean(intervals)), 3) if len(intervals) > 0 else None
    )

    if reps_count > 0:
        peak_amps = a_filtered[peaks]
        mean_amp = float(np.mean(peak_amps))
        if mean_amp > 0.0:
            raw_stability = 1.0 - (float(np.std(peak_amps)) / mean_amp)
            amplitude_stability = round(max(0.0, min(1.0, raw_stability)), 4)
        else:
            amplitude_stability = 0.0
    else:
        amplitude_stability = 0.0

    if avg_tempo_sec is not None and avg_tempo_sec > 0.0 and len(intervals) >= 2:
        tempo_cv = float(np.std(intervals)) / float(np.mean(intervals))
    else:
        tempo_cv = 0.0

    rms_omega = float(np.sqrt(np.mean(np.square(omega))))
    raw_deviation = 0.5 * tempo_cv + 0.5 * (rms_omega / OMEGA_NORM_DPS)
    technique_deviation = round(min(1.0, max(0.0, raw_deviation)), 4)

    return {
        "active_samples_count": len(active_samples),
        "total_samples_count": len(samples),
        "sampling_rate_hz": fs,
        "reps_count": reps_count,
        "avg_tempo_sec": avg_tempo_sec,
        "amplitude_stability": amplitude_stability,
        "technique_deviation": technique_deviation,
    }


def analyze_and_save_exercise_set(
    db: Session,
    exercise_set: models.ExerciseSet,
    device: Optional[models.Device],
    samples: Sequence[models.ImuSample],
) -> dict:
    """
    Обчислює IMU-метрики та транзакційно зберігає їх у таблицю exercise_set
    з урахуванням можливого ручного коригування (is_corrected).
    """
    metrics = compute_imu_metrics(samples=samples, device=device)

    effective_weight = (
        exercise_set.corrected_weight_kg
        if exercise_set.is_corrected and exercise_set.corrected_weight_kg is not None
        else exercise_set.weight_kg
    )
    effective_reps = (
        exercise_set.corrected_reps
        if exercise_set.is_corrected and exercise_set.corrected_reps is not None
        else metrics["reps_count"]
    )
    tonnage_kg = round(float(effective_weight) * float(effective_reps), 2)

    exercise_set.reps_count = metrics["reps_count"]
    exercise_set.avg_tempo_sec = metrics["avg_tempo_sec"]
    exercise_set.amplitude_stability = metrics["amplitude_stability"]
    exercise_set.technique_deviation = metrics["technique_deviation"]
    exercise_set.tonnage_kg = tonnage_kg

    try:
        db.commit()
        db.refresh(exercise_set)
    except SQLAlchemyError:
        db.rollback()
        raise

    metrics["tonnage_kg"] = tonnage_kg
    return metrics
