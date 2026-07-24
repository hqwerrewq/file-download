# File Download Service

Сервис на FastAPI: скачивает каталог текстовых файлов через внешнее API и считает статистику по цифрам.

Внешнее API: [docs](http://91.199.149.128:18001/docs) · [openapi.json](http://91.199.149.128:18001/openapi.json)

## Возможности

- Кнопка **«Скачать данные»** — полный обход каталога (`names` → `download` ≤3 → `downloaded` до пустого списка)
- Обработка `429` / `403` и паузы по `Retry-After`
- Прогресс: время старта по Новосибирску (НСК), N названий / M скачанных
- Список файлов с сортировкой по времени, пагинацией и выбором
- Расчёт частоты цифр `0–9` (общая и по файлам)

## Быстрый старт

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # Linux/macOS

pip install -r requirements.txt
copy .env.example .env          # Windows
# cp .env.example .env

uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Откройте http://127.0.0.1:8000

## Конфиг (`.env`)

| Переменная | Описание |
|---|---|
| `EXTERNAL_API_BASE_URL` | База внешнего API |
| `CANDIDATE_ID` | Значение заголовка `X-Candidate-Id` |
| `DATABASE_URL` | SQLite URL |
| `DATA_DIR` | Каталог для БД и файлов |
| `PAGE_SIZE` | Размер страницы списка |
| `REQUEST_DELAY_SECONDS` | Пауза между запросами к внешнему API (защита от 429/бана) |

## API

| Метод | Путь | Описание |
|---|---|---|
| `POST` | `/api/download/start` | Старт скачивания |
| `GET` | `/api/download/status` | Статус / прогресс |
| `GET` | `/api/download/access` | Проверка: не забанен ли клиент на внешнем API |
| `GET` | `/api/files` | Список файлов (`page`, `page_size`) |
| `POST` | `/api/files/calculate` | Статистика по выбранным |

Пример расчёта:

```json
{ "mode": "ids", "ids": [1, 2, 3] }
```

Режимы: `ids`, `page`, `all`.
