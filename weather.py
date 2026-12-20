#!/usr/bin/env python3
"""Сбор текущей погоды с Open-Meteo и сохранение истории в JSON Lines.

Использование:
    python weather.py                  # собрать замер и сохранить в data/weather.jsonl
    python weather.py --show 5         # показать последние 5 записей
    python weather.py --watch 15       # собирать каждые 15 минут (Ctrl+C — остановить)
    python weather.py --city khabarovsk --print
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API_URL = "https://api.open-meteo.com/v1/forecast"

CITIES: dict[str, dict[str, object]] = {
    "khabarovsk": {
        "name": "Хабаровск",
        "latitude": 48.4827,
        "longitude": 135.0838,
    },
}

CURRENT_FIELDS = (
    "temperature_2m",
    "apparent_temperature",
    "wind_speed_10m",
    "precipitation",
)
DAILY_FIELDS = (
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "wind_speed_10m_max",
)
TIMEZONE = "Asia/Vladivostok"

PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_FILE = PROJECT_DIR / "data" / "weather.jsonl"


def build_url(city: dict[str, object]) -> str:
    """Собрать URL запроса к Open-Meteo для города."""
    params = {
        "latitude": city["latitude"],
        "longitude": city["longitude"],
        "current": ",".join(CURRENT_FIELDS),
        "daily": ",".join(DAILY_FIELDS),
        "timezone": TIMEZONE,
        "forecast_days": 1,
    }
    return f"{API_URL}?{urllib.parse.urlencode(params)}"


def fetch(url: str, timeout: float = 10.0, retries: int = 3) -> dict:
    """Запросить API с повторами при сетевых ошибках."""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(2 ** (attempt - 1))
    raise RuntimeError(f"Не удалось получить данные ({retries} попыток): {last_error}")


def build_record(city_key: str, city: dict[str, object], data: dict) -> dict:
    """Превратить ответ API в запись для хранилища."""
    current = data["current"]
    daily = data["daily"]
    return {
        "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "city": city_key,
        "city_name": city["name"],
        "observed_at": current["time"],
        "current": {field: current.get(field) for field in CURRENT_FIELDS},
        "today": {
            "date": daily["time"][0],
            "min_c": daily["temperature_2m_min"][0],
            "max_c": daily["temperature_2m_max"][0],
            "precip_mm": daily["precipitation_sum"][0],
            "max_wind_kmh": daily["wind_speed_10m_max"][0],
        },
    }


def read_records(path: Path) -> list[dict]:
    """Прочитать все записи из JSONL-файла."""
    if not path.exists():
        return []
    records = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return records


def last_record_for_city(path: Path, city_key: str) -> dict | None:
    """Найти последнюю запись по городу (читаем хвост файла)."""
    if not path.exists():
        return None
    with path.open("rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - 4096))
        tail = fh.read().decode("utf-8", errors="ignore")
    for line in reversed(tail.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("city") == city_key:
            return record
    return None


def save_record(record: dict, path: Path, force: bool = False) -> bool:
    """Дописать запись в JSONL. Возвращает False, если это дубликат."""
    if not force:
        last = last_record_for_city(path, record["city"])
        if last and last.get("observed_at") == record["observed_at"]:
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return True


def collect(city_key: str, path: Path, force: bool = False, show: bool = False) -> bool:
    """Сделать замер для города и сохранить его."""
    city = CITIES[city_key]
    data = fetch(build_url(city))
    record = build_record(city_key, city, data)
    if show:
        print(json.dumps(record, ensure_ascii=False, indent=2))
    saved = save_record(record, path, force=force)
    current = record["current"]
    if saved:
        print(
            f"[{record['collected_at']}] {record['city_name']}: "
            f"{current['temperature_2m']}°C "
            f"(ощущается {current['apparent_temperature']}°C) -> сохранено",
            flush=True,
        )
    else:
        print(
            f"[{record['collected_at']}] {record['city_name']}: "
            f"замер {record['observed_at']} уже сохранён, пропуск",
            flush=True,
        )
    return saved


def show_last(path: Path, count: int) -> None:
    """Напечатать последние count записей."""
    records = read_records(path)
    if not records:
        print(f"Нет данных: {path}")
        return
    for record in records[-count:]:
        print(json.dumps(record, ensure_ascii=False, indent=2))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Сбор погоды с Open-Meteo в JSONL")
    parser.add_argument(
        "--city",
        default="khabarovsk",
        choices=sorted(CITIES),
        help="Город из справочника (по умолчанию: khabarovsk)",
    )
    parser.add_argument(
        "--path",
        type=Path,
        default=DEFAULT_DATA_FILE,
        help=f"Файл хранилища (по умолчанию: {DEFAULT_DATA_FILE})",
    )
    parser.add_argument(
        "--watch",
        type=int,
        metavar="MINUTES",
        help="Собирать в цикле каждые N минут",
    )
    parser.add_argument(
        "--show",
        type=int,
        metavar="N",
        help="Показать последние N записей и выйти",
    )
    parser.add_argument(
        "--print",
        dest="print_record",
        action="store_true",
        help="Печатать запись в JSON перед сохранением",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Сохранять даже дубликат по observed_at",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.show:
        show_last(args.path, args.show)
        return 0

    if args.watch:
        if args.watch <= 0:
            print("--watch должен быть положительным числом минут", file=sys.stderr)
            return 2
        print(f"Сбор каждые {args.watch} мин, Ctrl+C — остановить", flush=True)
        try:
            while True:
                try:
                    collect(args.city, args.path, force=args.force, show=args.print_record)
                except RuntimeError as exc:
                    print(f"Ошибка: {exc}", file=sys.stderr, flush=True)
                time.sleep(args.watch * 60)
        except KeyboardInterrupt:
            print("Остановлено пользователем", flush=True)
            return 0

    try:
        collect(args.city, args.path, force=args.force, show=args.print_record)
    except RuntimeError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
