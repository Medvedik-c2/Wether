"""Утренний дайджест: ситуация сейчас, прогноз на день, ближайшие осадки, опасные явления.

Важно: Open-Meteo не предоставляет официальных штормовых предупреждений
(МЧС/Росгидромет), поэтому опасные явления рассчитываются по нашим порогам,
указанным ниже, и носят справочный характер.
"""

from __future__ import annotations

from datetime import datetime, timezone

from openmeteo import TIMEZONE, extract_now

PRECIP_EPS = 0.1  # мм/ч — порог «осадки идут»

WEATHER_CODES: dict[int, str] = {
    0: "ясно",
    1: "преимущественно ясно",
    2: "переменная облачность",
    3: "пасмурно",
    45: "туман",
    48: "туман с изморозью",
    51: "слабая морось",
    53: "умеренная морось",
    55: "сильная морось",
    56: "слабая переохлаждённая морось",
    57: "сильная переохлаждённая морось",
    61: "слабый дождь",
    63: "умеренный дождь",
    65: "сильный дождь",
    66: "слабый переохлаждённый дождь",
    67: "сильный переохлаждённый дождь",
    71: "слабый снег",
    73: "умеренный снег",
    75: "сильный снег",
    77: "снежная крупа",
    80: "слабый ливень",
    81: "умеренный ливень",
    82: "сильный ливень",
    85: "слабый снегопад",
    86: "сильный снегопад",
    95: "гроза",
    96: "гроза с градом",
    99: "сильная гроза с градом",
}

COMPASS = ("С", "СВ", "В", "ЮВ", "Ю", "ЮЗ", "З", "СЗ")

LEVELS: dict[str, tuple[str, str, int]] = {
    "yellow": ("жёлтый", "умеренная опасность", 1),
    "orange": ("оранжевый", "высокая опасность", 2),
    "red": ("красный", "очень высокая опасность", 3),
}

# Пороги опасных явлений: (порог, уровень), от слабого к сильному.
FROST_THRESHOLDS = ((-30, "yellow"), (-35, "orange"), (-40, "red"))        # °C
HEAT_THRESHOLDS = ((30, "yellow"), (35, "orange"), (40, "red"))            # °C
WIND_GUST_THRESHOLDS = ((14, "yellow"), (21, "orange"), (28, "red"))       # м/с
PRECIP_12H_THRESHOLDS = ((15, "yellow"), (30, "orange"), (50, "red"))      # мм за 12 ч
SNOW_12H_THRESHOLDS = ((7, "yellow"), (15, "orange"), (25, "red"))         # см за 12 ч
VISIBILITY_THRESHOLDS = ((1000, "yellow"), (500, "orange"), (100, "red"))  # м

# Опасные явления по коду погоды WMO: код -> (семейство, название, уровень)
CODE_HAZARDS: dict[int, tuple[str, str, str]] = {
    95: ("thunderstorm", "Гроза", "yellow"),
    96: ("thunderstorm", "Гроза с градом", "orange"),
    99: ("thunderstorm", "Сильная гроза с градом", "red"),
    56: ("icing", "Слабая переохлаждённая морось (гололёд)", "yellow"),
    57: ("icing", "Сильная переохлаждённая морось (гололёд)", "orange"),
    66: ("icing", "Слабый переохлаждённый дождь (гололёд)", "orange"),
    67: ("icing", "Сильный переохлаждённый дождь (гололёд)", "red"),
}


def weather_text(code: int | None) -> str:
    if code is None:
        return "н/д"
    return WEATHER_CODES.get(code, f"код WMO {code}")


def wind_dir_text(deg: float | None) -> str | None:
    if deg is None:
        return None
    return COMPASS[int((deg % 360) / 45 + 0.5) % 8]


def current_hour_index(hourly: dict, local_time: str) -> int:
    """Индекс почасового ряда, соответствующий local_time (последний час <= local_time)."""
    times = hourly["time"]
    hour = local_time[:13]
    idx = 0
    for i, moment in enumerate(times):
        if moment[:13] <= hour:
            idx = i
        else:
            break
    return idx


def _rolling_sum(values: list, window: int) -> list[float]:
    """Скользящая сумма за window часов (значение i — сумма за часы i-window+1..i)."""
    out: list[float] = []
    total = 0.0
    for i, value in enumerate(values):
        total += value or 0.0
        if i >= window:
            total -= values[i - window] or 0.0
        out.append(round(total, 2))
    return out


def _period_text(starts_at: str, ends_at: str) -> str:
    a = datetime.fromisoformat(starts_at)
    b = datetime.fromisoformat(ends_at)
    if a.date() == b.date():
        return f"{a:%d.%m %H:%M}–{b:%H:%M}"
    return f"{a:%d.%m %H:%M}–{b:%d.%m %H:%M}"


def _level_text(level: str) -> str:
    name, meaning, _ = LEVELS[level]
    return f"{name} — {meaning}"


def _series_hazards(
    times: list[str],
    values: list,
    start: int,
    end: int,
    thresholds: tuple[tuple[float, str], ...],
    *,
    code: str,
    title: str,
    unit: str,
    lower_is_worse: bool,
    fmt: str = "{:.1f}",
) -> list[dict]:
    """Найти интервалы, где показатель выходит за пороги thresholds."""
    hits: list[tuple[int, str]] = []
    for i in range(start, min(end, len(times))):
        value = values[i] if i < len(values) else None
        if value is None:
            continue
        level = None
        for limit, lvl in thresholds:
            worse = value <= limit if lower_is_worse else value >= limit
            if worse:
                level = lvl
        if level:
            hits.append((i, level))
    if not hits:
        return []

    groups: list[list[tuple[int, str]]] = [[hits[0]]]
    for item in hits[1:]:
        if item[0] == groups[-1][-1][0] + 1:
            groups[-1].append(item)
        else:
            groups.append([item])

    hazards = []
    for group in groups:
        idxs = [i for i, _ in group]
        worst = max((lvl for _, lvl in group), key=lambda name: LEVELS[name][2])
        numbers = [values[i] for i in idxs if values[i] is not None]
        extreme = min(numbers) if lower_is_worse else max(numbers)
        hazards.append(
            {
                "code": code,
                "title": title,
                "level": worst,
                "level_text": _level_text(worst),
                "starts_at": times[idxs[0]],
                "ends_at": times[idxs[-1]],
                "hours": len(idxs),
                "extreme_value": extreme,
                "unit": unit,
                "description": (
                    f"{title}: {fmt.format(extreme)} {unit}, "
                    f"{_period_text(times[idxs[0]], times[idxs[-1]])}"
                ),
            }
        )
    return hazards


def _code_hazards(times: list[str], codes: list, start: int, end: int) -> list[dict]:
    """Опасные явления по коду погоды WMO (гроза, гололёд)."""
    hits: list[tuple[int, tuple[str, str, str]]] = []
    for i in range(start, min(end, len(codes))):
        info = CODE_HAZARDS.get(codes[i])
        if info:
            hits.append((i, info))
    if not hits:
        return []

    groups: list[list[tuple[int, tuple[str, str, str]]]] = [[hits[0]]]
    for item in hits[1:]:
        prev_i, prev_info = groups[-1][-1]
        if item[0] == prev_i + 1 and item[1][0] == prev_info[0]:
            groups[-1].append(item)
        else:
            groups.append([item])

    hazards = []
    for group in groups:
        worst_i, worst_info = max(group, key=lambda pair: LEVELS[pair[1][2]][2])
        family, title, level = worst_info
        idxs = [i for i, _ in group]
        hazards.append(
            {
                "code": family,
                "title": title,
                "level": level,
                "level_text": _level_text(level),
                "starts_at": times[idxs[0]],
                "ends_at": times[idxs[-1]],
                "hours": len(idxs),
                "weather_code": codes[worst_i],
                "description": f"{title}: {_period_text(times[idxs[0]], times[idxs[-1]])}",
            }
        )
    return hazards


def detect_hazards(data: dict, horizon_hours: int = 24) -> list[dict]:
    """Опасные явления на ближайшие horizon_hours часов (по нашим порогам)."""
    hourly = data["hourly"]
    times = hourly["time"]
    start = current_hour_index(hourly, data["current"]["time"])
    end = min(len(times), start + horizon_hours)

    hazards: list[dict] = []
    temperatures = hourly["temperature_2m"]
    hazards += _series_hazards(
        times, temperatures, start, end, FROST_THRESHOLDS,
        code="frost", title="Сильный мороз", unit="°C",
        lower_is_worse=True, fmt="{:+.1f}",
    )
    hazards += _series_hazards(
        times, temperatures, start, end, HEAT_THRESHOLDS,
        code="heat", title="Сильная жара", unit="°C",
        lower_is_worse=False, fmt="{:+.1f}",
    )
    hazards += _series_hazards(
        times, hourly["wind_gusts_10m"], start, end, WIND_GUST_THRESHOLDS,
        code="wind", title="Сильный ветер (порывы)", unit="м/с",
        lower_is_worse=False,
    )
    hazards += _series_hazards(
        times, _rolling_sum(hourly["precipitation"], 12), start, end, PRECIP_12H_THRESHOLDS,
        code="precipitation", title="Сильные осадки за 12 ч", unit="мм",
        lower_is_worse=False,
    )
    hazards += _series_hazards(
        times, _rolling_sum(hourly["snowfall"], 12), start, end, SNOW_12H_THRESHOLDS,
        code="snowfall", title="Сильный снег за 12 ч", unit="см",
        lower_is_worse=False,
    )
    if hourly.get("visibility"):
        hazards += _series_hazards(
            times, hourly["visibility"], start, end, VISIBILITY_THRESHOLDS,
            code="fog", title="Туман / низкая видимость", unit="м",
            lower_is_worse=True, fmt="{:.0f}",
        )
    hazards += _code_hazards(times, hourly["weather_code"], start, end)

    hazards.sort(key=lambda item: (-LEVELS[item["level"]][2], item["starts_at"]))
    return hazards


def _precip_kind(snow_cm: float, liquid_mm: float) -> str:
    if snow_cm > 0 and liquid_mm <= 0:
        return "снег"
    if snow_cm > 0:
        return "смешанные осадки"
    return "дождь"


def _hours_between(a: str, b: str) -> float:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 3600


def find_nearest_precipitation(data: dict) -> dict:
    """Ближайший период с осадками в пределах горизонта прогноза (16 сут)."""
    hourly = data["hourly"]
    times = hourly["time"]
    precip = hourly["precipitation"]
    snow = hourly.get("snowfall") or [0.0] * len(times)
    rain = hourly.get("rain") or [0.0] * len(times)
    showers = hourly.get("showers") or [0.0] * len(times)
    probability = hourly.get("precipitation_probability") or []
    codes = hourly.get("weather_code") or []

    start = current_hour_index(hourly, data["current"]["time"])
    horizon_hours = len(times) - start

    first = next((i for i in range(start, len(times)) if (precip[i] or 0.0) >= PRECIP_EPS), None)
    if first is not None:
        total = 0.0
        snow_total = 0.0
        liquid_total = 0.0
        max_prob: float | None = None
        peaks_at = first
        end_i = first
        gap = 0
        i = first
        while i < len(times) and gap <= 1:  # разрыв в 1 час внутри события допускаем
            amount = precip[i] or 0.0
            if amount >= PRECIP_EPS:
                gap = 0
                end_i = i
                total += amount
                snow_total += snow[i] or 0.0
                liquid_total += (rain[i] or 0.0) + (showers[i] or 0.0)
                if amount >= (precip[peaks_at] or 0.0):
                    peaks_at = i
                if probability:
                    prob = probability[i]
                    if prob is not None and (max_prob is None or prob > max_prob):
                        max_prob = prob
            else:
                gap += 1
            i += 1
        code = codes[peaks_at] if codes and peaks_at < len(codes) else None
        hours_ahead = _hours_between(times[start], times[first])
        return {
            "found": True,
            "starts_at": times[first],
            "ends_at": times[end_i],
            "duration_hours": end_i - first + 1,
            "total_mm": round(total, 1),
            "kind": _precip_kind(snow_total, liquid_total),
            "max_probability_pct": max_prob,
            "weather_code": code,
            "weather_text": weather_text(code),
            "hours_ahead": round(hours_ahead, 1),
            "days_ahead": round(hours_ahead / 24, 1),
        }

    # по сумме осадков ничего нет — подскажем ближайший час с заметной вероятностью
    hint = None
    if probability:
        for i in range(start, len(times)):
            prob = probability[i]
            if prob is not None and prob >= 50:
                hint = {
                    "starts_at": times[i],
                    "hours_ahead": round(_hours_between(times[start], times[i]), 1),
                    "probability_pct": prob,
                    "kind": _precip_kind(snow[i] or 0.0, (rain[i] or 0.0) + (showers[i] or 0.0)),
                }
                break
    return {
        "found": False,
        "horizon_hours": horizon_hours,
        "horizon_days": round(horizon_hours / 24),
        "probability_hint": hint,
    }


def today_forecast(data: dict) -> dict:
    """Прогноз на текущий день из суточных агрегатов."""
    daily = data["daily"]
    code = daily["weather_code"][0]
    direction = daily["wind_direction_10m_dominant"][0]
    return {
        "date": daily["time"][0],
        "weather_code": code,
        "weather_text": weather_text(code),
        "min_c": daily["temperature_2m_min"][0],
        "max_c": daily["temperature_2m_max"][0],
        "apparent_min_c": daily["apparent_temperature_min"][0],
        "apparent_max_c": daily["apparent_temperature_max"][0],
        "precipitation_sum_mm": daily["precipitation_sum"][0],
        "precipitation_probability_max_pct": daily["precipitation_probability_max"][0],
        "wind_max_ms": daily["wind_speed_10m_max"][0],
        "wind_gusts_max_ms": daily["wind_gusts_10m_max"][0],
        "wind_dir_dominant_deg": direction,
        "wind_dir_dominant_text": wind_dir_text(direction),
        "sunrise": daily["sunrise"][0],
        "sunset": daily["sunset"][0],
        "daylight_hours": round((daily["daylight_duration"][0] or 0) / 3600, 1),
        "uv_index_max": daily["uv_index_max"][0],
    }


def build_digest(city_key: str, city: dict[str, object], data: dict, *, hazard_hours: int = 24) -> dict:
    """Собрать дайджест: ситуация сейчас, прогноз на день, осадки, опасные явления, текст."""
    digest: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "city": city_key,
        "city_name": city["name"],
        "timezone": TIMEZONE,
        "now": extract_now(data),
        "today": today_forecast(data),
        "nearest_precipitation": find_nearest_precipitation(data),
        "hazards": {
            "horizon_hours": hazard_hours,
            "note": "рассчитано по порогам проекта; не является официальным предупреждением МЧС/Росгидромета",
            "items": detect_hazards(data, hazard_hours),
        },
        "summary": [],
    }
    digest["summary"] = build_summary(digest)
    return digest


def _s(value, digits: int = 1, sign: bool = False) -> str:
    if value is None:
        return "н/д"
    return f"{value:+.{digits}f}" if sign else f"{value:.{digits}f}"


def _dm(date_str: str) -> str:
    return datetime.fromisoformat(date_str).strftime("%d.%m")


def _hm(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%H:%M")


def _moment(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%d.%m %H:%M")


def build_summary(digest: dict) -> list[str]:
    """Человекочитаемые строки дайджеста (для утреннего отчёта)."""
    now = digest["now"]
    today = digest["today"]
    lines: list[str] = []

    observed = datetime.fromisoformat(now["observed_at"])
    lines.append(f"{digest['city_name']} — {observed:%d.%m.%Y %H:%M} ({digest['timezone']})")
    lines.append(
        f"Сейчас: {_s(now['temperature_c'], sign=True)} °C "
        f"(ощущается {_s(now['apparent_c'], sign=True)} °C), {weather_text(now.get('weather_code'))}; "
        f"ветер {wind_dir_text(now['wind_dir_deg']) or 'н/д'} {_s(now['wind_ms'])} м/с, "
        f"порывы {_s(now['wind_gust_ms'])} м/с; влажность {_s(now['humidity_pct'], 0)}%; "
        f"давление {_s(now['pressure_surface_hpa'])} гПа на уровне земли; "
        f"облачность {_s(now['cloud_cover_pct'], 0)}%; осадки {_s(now['precipitation_mm'])} мм; "
        f"почва (7–28 см) {_s(now['soil_temp_7_28_c'], sign=True)} °C"
    )
    lines.append(
        f"Прогноз на {_dm(today['date'])}: {_s(today['min_c'], sign=True)}…{_s(today['max_c'], sign=True)} °C "
        f"(ощущается {_s(today['apparent_min_c'], sign=True)}…{_s(today['apparent_max_c'], sign=True)} °C), "
        f"{today['weather_text']}; осадки {_s(today['precipitation_sum_mm'])} мм, "
        f"вероятность до {_s(today['precipitation_probability_max_pct'], 0)}%; "
        f"ветер до {_s(today['wind_max_ms'])} м/с, порывы до {_s(today['wind_gusts_max_ms'])} м/с, "
        f"{today['wind_dir_dominant_text'] or 'н/д'}; УФ-индекс до {_s(today['uv_index_max'])}"
    )
    lines.append(
        f"Восход {_hm(today['sunrise'])}, закат {_hm(today['sunset'])}, "
        f"световой день {_s(today['daylight_hours'])} ч"
    )

    precip = digest["nearest_precipitation"]
    if precip["found"]:
        lines.append(
            f"Ближайшие осадки: {_period_text(precip['starts_at'], precip['ends_at'])} "
            f"(через {_s(precip['days_ahead'])} сут) — {precip['kind']}, "
            f"{_s(precip['total_mm'])} мм за {precip['duration_hours']} ч, "
            f"вероятность до {_s(precip['max_probability_pct'], 0)}%"
        )
    else:
        text = f"Ближайшие осадки: в пределах {precip['horizon_days']} сут не ожидаются"
        hint = precip.get("probability_hint")
        if hint:
            text += (
                f" (по вероятности: {_moment(hint['starts_at'])} — "
                f"{_s(hint['probability_pct'], 0)}%, {hint['kind']})"
            )
        lines.append(text)

    hazards = digest["hazards"]
    if hazards["items"]:
        lines.append(f"Опасные явления (ближайшие {hazards['horizon_hours']} ч):")
        for item in hazards["items"]:
            lines.append(f"- {item['level_text'].capitalize()}: {item['description']}")
    else:
        lines.append(f"Опасных явлений в ближайшие {hazards['horizon_hours']} ч не ожидается.")

    return lines
