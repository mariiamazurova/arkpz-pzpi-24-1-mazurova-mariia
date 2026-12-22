from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SUPPORTED_LOCALES = ("uk-UA", "en-US")
DEFAULT_LOCALE = "uk-UA"
KG_TO_LBS_FACTOR = 2.20462262
TEXT_DIRECTION = "ltr"

# Явний порядок української абетки для незалежного від системної локалі ОС сортування
_UK_ALPHABET = "абвгґдеєжзиіїйклмнопрстуфхцчшщьюя"
_EN_ALPHABET = "abcdefghijklmnopqrstuvwxyz"
_CHAR_RANK: dict[str, tuple[int, int]] = {}
for idx, ch in enumerate(_UK_ALPHABET):
    _CHAR_RANK[ch] = (0, idx)
for idx, ch in enumerate(_EN_ALPHABET):
    _CHAR_RANK[ch] = (1, idx)


def normalize_locale(locale: Optional[str]) -> str:
    """Повертає підтримувану локаль або локаль за замовчуванням (uk-UA)."""
    if locale in SUPPORTED_LOCALES:
        return locale
    return DEFAULT_LOCALE


def get_localized_exercise_name(
    name_uk: Optional[str],
    name_en: Optional[str],
    locale: Optional[str] = DEFAULT_LOCALE,
) -> str:
    """Обирає локалізовану назву вправи з резервним переходом на наявне поле."""
    loc = normalize_locale(locale)
    if loc == "en-US":
        return (name_en or name_uk or "").strip()
    return (name_uk or name_en or "").strip()


def convert_weight(weight_kg: float, target_unit: str = "kg") -> float:
    """Конвертує масу з кілограмів у фунти (lbs) або повертає у кілограмах з округленням до 2 знаків."""
    if target_unit == "lbs":
        return round(float(weight_kg) * KG_TO_LBS_FACTOR, 2)
    return round(float(weight_kg), 2)


def lbs_to_kg(weight_lbs: float) -> float:
    """Зворотна конвертація маси з фунтів (lbs) у кілограми (kg)."""
    return round(float(weight_lbs) / KG_TO_LBS_FACTOR, 2)


def safe_zoneinfo(tz_name: Optional[str]) -> ZoneInfo:
    """Повертає об'єкт ZoneInfo з безпечним переходом на UTC у разі невалідної назви зони."""
    if not tz_name:
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def convert_utc_to_local(
    dt_utc: Optional[datetime],
    tz_name: Optional[str] = "UTC",
) -> Optional[datetime]:
    """Перетворює часову мітку UTC у локальний час користувача."""
    if dt_utc is None:
        return None
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    return dt_utc.astimezone(safe_zoneinfo(tz_name))


def format_datetime_localized(
    dt_utc: Optional[datetime],
    locale: Optional[str] = DEFAULT_LOCALE,
    tz_name: Optional[str] = "UTC",
) -> Optional[str]:
    """
    Форматує UTC-час у часовому поясі користувача:
    - uk-UA: DD.MM.YYYY HH:mm
    - en-US: MM/DD/YYYY hh:mm AM/PM
    """
    local_dt = convert_utc_to_local(dt_utc, tz_name)
    if local_dt is None:
        return None
    loc = normalize_locale(locale)
    if loc == "en-US":
        return local_dt.strftime("%m/%d/%Y %I:%M %p")
    return local_dt.strftime("%d.%m.%Y %H:%M")


def ukrainian_sort_key(text: str) -> list[tuple[int, int]]:
    """
    Формує ключ сортування з урахуванням літер української абетки (ґ, є, і, ї),
    незалежно від налаштувань системної локалі Windows.
    """
    result: list[tuple[int, int]] = []
    for ch in text.strip().lower():
        if ch in _CHAR_RANK:
            result.append(_CHAR_RANK[ch])
        elif ch.isdigit():
            result.append((2, ord(ch)))
        else:
            result.append((3, ord(ch)))
    return result
