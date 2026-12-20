"""CSV-хранилище почасовых замеров погоды (append-only, одна строка = один час)."""

from __future__ import annotations

import csv
from pathlib import Path

COLUMNS = (
    "observed_at",
    "collected_at",
    "city",
    "temperature_c",
    "apparent_c",
    "wind_ms",
    "wind_dir_deg",
    "wind_gust_ms",
    "humidity_pct",
    "precipitation_mm",
    "pressure_surface_hpa",
    "cloud_cover_pct",
    "soil_temp_7_28_c",
)

TAIL_BYTES = 4096


def _hour_of(observed_at: str) -> str:
    """Ключ часа: '2026-12-20T11:15' -> '2026-12-20T11'."""
    return observed_at[:13]


def _cell(value: object):
    if value is None:
        return ""
    if isinstance(value, float):
        return round(value, 2)
    return value


def last_hour(path: Path, city_key: str) -> str | None:
    """Час последней записи по городу (читаем только хвост файла)."""
    if not path.exists() or path.stat().st_size == 0:
        return None
    with path.open("rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - TAIL_BYTES))
        tail = fh.read().decode("utf-8", errors="ignore")
    for line in reversed(tail.splitlines()):
        if not line.strip():
            continue
        parsed = next(csv.reader([line]), None)
        if not parsed or len(parsed) != len(COLUMNS):
            continue
        row = dict(zip(COLUMNS, parsed))
        if row["city"] == city_key:
            return _hour_of(row["observed_at"])
    return None


def append_row(path: Path, row: dict, *, skip_duplicate_hour: bool = True) -> bool:
    """Дописать строку в CSV. False — если за этот час по городу запись уже есть."""
    if skip_duplicate_hour and last_hour(path, row["city"]) == _hour_of(row["observed_at"]):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        if is_new:
            writer.writerow(COLUMNS)
        writer.writerow([_cell(row.get(col)) for col in COLUMNS])
    return True
