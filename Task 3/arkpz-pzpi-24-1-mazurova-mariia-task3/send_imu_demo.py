"""
Допоміжний скрипт для надсилання синтетичного 50 Гц масиву IMU-замірів
(включно з ділянкою has_contact=False) на ендпоїнт POST /iot/imu-samples.
"""

import argparse
import json
import math
import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone


def generate_synthetic_imu_samples(
    reps: int = 6,
    fs_hz: int = 50,
    rep_period_sec: float = 1.6,
    no_contact_samples: int = 25,
) -> list[dict]:
    """Генерує реалістичний синтетичний потік IMU 50 Гц із заданою кількістю повторень."""
    samples: list[dict] = []
    start_time = datetime.now(timezone.utc)
    dt = 1.0 / fs_hz

    # Початкова пауза без контакту з грифом (has_contact=False)
    for i in range(no_contact_samples):
        ts = (start_time + timedelta(seconds=i * dt)).isoformat()
        samples.append(
            {
                "timestamp_utc": ts,
                "ax": 0.05,
                "ay": -0.02,
                "az": 9.81,
                "gx": 1.2,
                "gy": -0.5,
                "gz": 0.3,
                "has_contact": False,
            }
        )

    # Активна фаза виконання повторень (has_contact=True)
    active_duration_sec = reps * rep_period_sec
    active_count = int(active_duration_sec * fs_hz)
    for i in range(active_count):
        t = i * dt
        ts = (
            start_time + timedelta(seconds=(no_contact_samples + i) * dt)
        ).isoformat()
        # Синусоїдальне динамічне прискорення з амплітудою ~3.5 м/с^2 та гравітацією 9.80665
        phase = 2.0 * math.pi * (t / rep_period_sec)
        az = 9.80665 + 3.5 * math.sin(phase)
        ax = 0.25 * math.cos(phase)
        ay = 0.15 * math.sin(2.0 * phase)
        gx = 18.0 * math.cos(phase)
        gy = 8.0 * math.sin(phase)
        gz = 4.0 * math.sin(0.5 * phase)
        samples.append(
            {
                "timestamp_utc": ts,
                "ax": round(ax, 4),
                "ay": round(ay, 4),
                "az": round(az, 4),
                "gx": round(gx, 4),
                "gy": round(gy, 4),
                "gz": round(gz, 4),
                "has_contact": True,
            }
        )

    return samples


def send_imu_batch(
    base_url: str,
    device_api_key: str,
    exercise_set_id: int,
    reps: int = 6,
) -> None:
    """Відправляє згенерований пакет IMU-замірів на сервер Sarkon."""
    url = f"{base_url.rstrip('/')}/iot/imu-samples"
    samples = generate_synthetic_imu_samples(reps=reps)
    payload = json.dumps(
        {"exercise_set_id": exercise_set_id, "samples": samples},
        ensure_ascii=False,
    ).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Device-API-Key": device_api_key,
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            print(f"HTTP {resp.status}: успішно завантажено {len(body)} IMU-замірів.")
    except urllib.error.HTTPError as err:
        error_body = err.read().decode("utf-8", errors="replace")
        print(f"HTTP {err.code}: {error_body}")
        raise SystemExit(1)


def main() -> None:
    """Точка входу CLI для запуску демонстраційного завантаження IMU."""
    parser = argparse.ArgumentParser(
        description="Надсилання синтетичних IMU-даних 50 Гц на POST /iot/imu-samples"
    )
    parser.add_argument(
        "--device-api-key",
        default=os.getenv("DEVICE_API_KEY", ""),
        help="API-ключ пристрою (або змінна середовища DEVICE_API_KEY)",
    )
    parser.add_argument(
        "--exercise-set-id",
        type=int,
        default=int(os.getenv("EXERCISE_SET_ID", "0")),
        help="ID підходу вправи (або змінна середовища EXERCISE_SET_ID)",
    )
    parser.add_argument(
        "--base-url",
        default=os.getenv("SARKON_BASE_URL", "http://127.0.0.1:8001"),
        help="Базовий URL сервера Sarkon (за замовчуванням http://127.0.0.1:8001)",
    )
    parser.add_argument(
        "--reps",
        type=int,
        default=6,
        help="Кількість синтетичних повторень у підході (за замовчуванням 6)",
    )

    args = parser.parse_args()
    if not args.device_api_key or args.exercise_set_id <= 0:
        parser.error(
            "Потрібно вказати --device-api-key та --exercise-set-id > 0 "
            "(або відповідні змінні середовища)."
        )

    send_imu_batch(
        base_url=args.base_url,
        device_api_key=args.device_api_key,
        exercise_set_id=args.exercise_set_id,
        reps=args.reps,
    )


if __name__ == "__main__":
    main()
