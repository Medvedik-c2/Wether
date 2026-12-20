"""Клиент Open-Meteo API (https://open-meteo.com/en/docs).

Единицы: температура — °C, ветер — м/с, осадки — мм, снег — см,
давление — гПа, облачность/влажность — %.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

API_URL = "https://api.open-meteo.com/v1/forecast"
TIMEZONE = "Asia/Vladivostok"

CURRENT_VARS = (
    "temperature_2m",
    "apparent_temperature",
    "relative_humidity_2m",
    "precipitation",
    "surface_pressure",
    "cloud_cover",
    "wind_speed_10m",
    "wind_direction_10m",
    "wind_gusts_10m",
    "weather_code",
)

SOIL_VAR = "soil_temperature_7_to_28cm"

HOURLY_DIGEST_VARS = (
    "precipitation",
    "rain",
    "showers",
    "snowfall",
    "precipitation_probability",
    "weather_code",
    "visibility",
    "wind_gusts_10m",
    "temperature_2m",
    SOIL_VAR,
)

DAILY_VARS = (
    "weather_code",
    "temperature_2m_min",
    "temperature_2m_max",
    "apparent_temperature_min",
    "apparent_temperature_max",
    "precipitation_sum",
    "precipitation_probability_max",
    "wind_speed_10m_max",
    "wind_gusts_10m_max",
    "wind_direction_10m_dominant",
    "sunrise",
    "sunset",
    "daylight_duration",
    "uv_index_max",
)

DIGEST_DAYS = 16


def _build_url(city: dict[str, object], **extra: object) -> str:
    params: dict[str, object] = {
        "latitude": city["latitude"],
        "longitude": city["longitude"],
        "timezone": TIMEZONE,
        "wind_speed_unit": "ms",
    }
    params.update(extra)
    return f"{API_URL}?{urllib.parse.urlencode(params)}"


def fetch_json(url: str, timeout: float = 30.0, retries: int = 3) -> dict:
    """Запросить API с повторами при сетевых ошибках."""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and data.get("error"):
                raise RuntimeError(f"API вернул ошибку: {data.get('reason')}")
            return data
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(2 ** (attempt - 1))
    raise RuntimeError(f"Не удалось получить данные ({retries} попыток): {last_error}")


def fetch_current(city: dict[str, object]) -> dict:
    """Текущая погода + почасовáя температура почвы (для замера в CSV)."""
    url = _build_url(
        city,
        current=",".join(CURRENT_VARS),
        hourly=SOIL_VAR,
        forecast_days=1,
    )
    return fetch_json(url)


def fetch_digest(city: dict[str, object]) -> dict:
    """Текущая погода + почасовой ряд на 16 дней + суточные агрегаты (для дайджеста)."""
    url = _build_url(
        city,
        current=",".join(CURRENT_VARS),
        hourly=",".join(HOURLY_DIGEST_VARS),
        daily=",".join(DAILY_VARS),
        forecast_days=DIGEST_DAYS,
    )
    return fetch_json(url, timeout=40.0)


def hourly_at(data: dict, variable: str, local_time: str, default=None):
    """Значение почасовой переменной на час, соответствующий local_time."""
    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []
    values = hourly.get(variable)
    if not values or not times:
        return default
    hour = local_time[:13]
    idx = None
    for i, moment in enumerate(times):
        key = moment[:13]
        if key == hour:
            idx = i
            break
        if key < hour:
            idx = i
        else:
            break
    if idx is None:
        return default
    value = values[idx]
    return default if value is None else value


def extract_now(data: dict) -> dict:
    """Собрать «ситуацию сейчас» из ответа API в единый словарь."""
    current = data["current"]
    return {
        "observed_at": current["time"],
        "temperature_c": current.get("temperature_2m"),
        "apparent_c": current.get("apparent_temperature"),
        "wind_ms": current.get("wind_speed_10m"),
        "wind_dir_deg": current.get("wind_direction_10m"),
        "wind_gust_ms": current.get("wind_gusts_10m"),
        "humidity_pct": current.get("relative_humidity_2m"),
        "precipitation_mm": current.get("precipitation"),
        "pressure_surface_hpa": current.get("surface_pressure"),
        "cloud_cover_pct": current.get("cloud_cover"),
        "soil_temp_7_28_c": hourly_at(data, SOIL_VAR, current["time"]),
        "weather_code": current.get("weather_code"),
    }
