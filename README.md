# Wether — сбор и сохранение данных о погоде

Скрипт собирает текущую погоду и суточный прогноз с [Open-Meteo](https://open-meteo.com/)
(бесплатный API, без ключа) и складывает замеры в append-only файл `data/weather.jsonl`.

## Требования

- Python 3.10+ (используется только стандартная библиотека)

## Использование

```powershell
# разовый замер и сохранение
python weather.py

# показать запись в JSON и сохранить
python weather.py --print

# показывать последние 5 записей
python weather.py --show 5

# собирать каждые 15 минут (Ctrl+C — остановить)
python weather.py --watch 15

# другой файл хранилища / принудительная запись дубликата
python weather.py --path data/test.jsonl --force
```

## Формат записи

Одна строка JSON на замер (`data/weather.jsonl`):

```json
{
  "collected_at": "2026-12-20T05:12:34+00:00",
  "city": "khabarovsk",
  "city_name": "Хабаровск",
  "observed_at": "2026-12-20T15:15",
  "current": {
    "temperature_2m": -21.4,
    "apparent_temperature": -26.1,
    "wind_speed_10m": 7.2,
    "precipitation": 0.0
  },
  "today": {
    "date": "2026-12-20",
    "min_c": -23.9,
    "max_c": -17.2,
    "precip_mm": 0.0,
    "max_wind_kmh": 14.4
  }
}
```

- `collected_at` — момент сбора (UTC, ISO 8601)
- `observed_at` — время наблюдения по данным API (локальное для `Asia/Vladivostok`)
- Повторный замер с тем же `observed_at` не записывается (обойти: `--force`)

## Города

Справочник `CITIES` в начале `weather.py`: ключ, название, широта, долгота.
Добавьте новый город и передайте `--city <ключ>`.

## Ограничения

- Open-Meteo обновляет `current` примерно раз в 15 минут — чаще собирать смысла нет.
- Файл `data/` не коммитится (см. `.gitignore`).
