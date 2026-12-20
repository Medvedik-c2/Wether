#!/usr/bin/env python3
"""Сбор погоды в CSV (раз в час) и формирование утреннего дайджеста по запросу.

Использование:
    python weather.py                          # замер -> data/weather.csv (пропуск, если час уже записан)
    python weather.py --watch 60               # повторять сбор каждые 60 минут
    python weather.py --show 5                 # последние 5 строк CSV
    python weather.py --digest                 # дайджест -> reports/digest_<timestamp>.json (CSV не меняется)
    python weather.py --digest out.json --text # дайджест в указанный файл + текстовая сводка в консоль
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from openmeteo import extract_now, fetch_current, fetch_digest
from report import build_digest
from storage import COLUMNS, append_row

CITIES: dict[str, dict[str, object]] = {
    "khabarovsk": {
        "name": "Хабаровск",
        "latitude": 48.4827,
        "longitude": 135.0838,
    },
}

PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_CSV = PROJECT_DIR / "data" / "weather.csv"
REPORTS_DIR = PROJECT_DIR / "reports"


def build_row(city_key: str, now: dict) -> dict:
    """Строка CSV: поля замера из extract_now + метаданные."""
    row: dict = {
        "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "city": city_key,
    }
    for col in COLUMNS:
        if col in now:
            row[col] = now[col]
    return row


def collect(city_key: str, csv_path: Path) -> bool:
    """Снять текущую погоду и дописать час в CSV. False — час уже записан."""
    city = CITIES[city_key]
    data = fetch_current(city)
    row = build_row(city_key, extract_now(data))
    saved = append_row(csv_path, row)
    stamp = row["observed_at"][5:16].replace("T", " ")
    if saved:
        print(
            f"[{stamp}] {city['name']}: {row['temperature_c']} °C "
            f"(ощущается {row['apparent_c']} °C) -> {csv_path.name}",
            flush=True,
        )
    else:
        print(f"[{stamp}] {city['name']}: час уже записан в {csv_path.name}, пропуск", flush=True)
    return saved


def make_digest(city_key: str, out_path: Path | None, hazard_hours: int, print_text: bool) -> Path:
    """Сформировать одноразовый файл дайджеста. Основной CSV не изменяется."""
    city = CITIES[city_key]
    data = fetch_digest(city)
    digest = build_digest(city_key, city, data, hazard_hours=hazard_hours)
    if out_path is None:
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        out_path = REPORTS_DIR / f"digest_{stamp}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(out_path, flush=True)
    if print_text:
        print()
        print("\n".join(digest["summary"]))
    return out_path


def show_last(csv_path: Path, count: int) -> None:
    """Напечатать заголовок CSV и последние count строк."""
    if not csv_path.exists():
        print(f"Нет данных: {csv_path}")
        return
    lines = [line for line in csv_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    data_lines = lines[1:]
    if not data_lines:
        print(f"Нет данных: {csv_path}")
        return
    print(lines[0])
    for line in data_lines[-max(count, 1):]:
        print(line)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Погода Хабаровска: почасовой сбор в CSV и утренний дайджест"
    )
    parser.add_argument(
        "--city",
        default="khabarovsk",
        choices=sorted(CITIES),
        help="Город из справочника (по умолчанию: khabarovsk)",
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=DEFAULT_CSV,
        help=f"CSV-хранилище (по умолчанию: {DEFAULT_CSV})",
    )
    parser.add_argument(
        "--digest",
        nargs="?",
        const="",
        default=None,
        metavar="PATH",
        help="сформировать дайджест в отдельный файл (без PATH — reports/digest_<timestamp>.json); CSV не изменяется",
    )
    parser.add_argument(
        "--text",
        action="store_true",
        help="напечатать текстовую сводку (используется вместе с --digest)",
    )
    parser.add_argument(
        "--hazard-hours",
        type=int,
        default=24,
        metavar="N",
        help="горизонт поиска опасных явлений в дайджесте, часов (по умолчанию: 24)",
    )
    parser.add_argument(
        "--show",
        type=int,
        metavar="N",
        help="показать последние N строк CSV и выйти",
    )
    parser.add_argument(
        "--watch",
        type=int,
        metavar="MINUTES",
        help="повторять сбор каждые N минут (Ctrl+C — остановить)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.show:
        show_last(args.csv, args.show)
        return 0

    if args.text and args.digest is None:
        print("--text используется только вместе с --digest", file=sys.stderr)
        return 2

    if args.digest is not None:
        out = Path(args.digest) if args.digest else None
        try:
            make_digest(args.city, out, args.hazard_hours, args.text)
        except RuntimeError as exc:
            print(f"Ошибка: {exc}", file=sys.stderr)
            return 1
        return 0

    if args.watch is not None:
        if args.watch <= 0:
            print("--watch должен быть положительным числом минут", file=sys.stderr)
            return 2
        print(f"Сбор каждые {args.watch} мин, Ctrl+C — остановить", flush=True)
        try:
            while True:
                try:
                    collect(args.city, args.csv)
                except RuntimeError as exc:
                    print(f"Ошибка: {exc}", file=sys.stderr, flush=True)
                time.sleep(args.watch * 60)
        except KeyboardInterrupt:
            print("Остановлено пользователем", flush=True)
            return 0

    try:
        collect(args.city, args.csv)
    except RuntimeError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
