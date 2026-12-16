# Py Online Shop

Асинхронный backend интернет-магазина на FastAPI. Через Swagger UI можно пройти путь от регистрации до оформления заказа.

## Возможности

- Регистрация, вход по JWT и роли USER и ADMIN.
- Каталог с категориями, фильтрами по цене и рейтингу, отзывами и историей просмотров.
- Корзина для гостей и покупателей, объединение корзин после входа.
- Товарные акции, промокоды, персональные скидки и приветственные бонусы.
- Оформление заказа с контактами и адресом, история заказов и управление статусами.

## Быстрый запуск

Нужны Docker с запущенным движком и Docker Compose v2 или новее. Для первого запуска нужен интернет. Python и uv устанавливаются в образе.

Скачайте репозиторий и перейдите в каталог проекта.

```bash
git clone https://github.com/kenpxrk1/py-online-shop.git
cd py-online-shop
```

Если получили ZIP, распакуйте архив и откройте терминал в папке с `compose.yaml` и `pyproject.toml`. Скопируйте пример конфигурации, если у вас ещё нет `.env`.

```bash
cp .env.example .env
docker compose up --build
```

В PowerShell для копирования используйте `Copy-Item .env.example .env`.

При первом старте PostgreSQL 17 создаёт пользователя и базу в именованном томе. После проверки готовности базы контейнер API применяет миграции Alembic и запускает Uvicorn. Для запуска в фоне добавьте `-d`.

| Что открыть | Адрес |
|---|---|
| Проверка API | [localhost:8000/health](http://localhost:8000/health) |
| Swagger UI | [localhost:8000/docs](http://localhost:8000/docs) |
| ReDoc | [localhost:8000/redoc](http://localhost:8000/redoc) |
| Схема OpenAPI | [localhost:8000/openapi.json](http://localhost:8000/openapi.json) |

Базовый адрес API — `http://localhost:8000`. У корневого пути `/` нет обработчика. Для проверки откройте `/health` и убедитесь, что ответ содержит `{"status":"ok"}`. Если порт занят, измените `API_PORT` в `.env` и подставьте его в адреса.

### Настройка доступа

- Для обычной регистрации вызовите в Swagger `POST /api/v1/auth/register`, затем `POST /api/v1/auth/login`. Вставьте значение `access_token` в **Authorize**.
- Каталог изначально пуст. Чтобы добавить товары через Swagger, до запуска задайте в `.env` переменные `CREATE_ADMIN_ACCOUNT_ON_STARTUP=true`, `ADMIN_ACCOUNT_LOGIN` (email в нижнем регистре) и `ADMIN_ACCOUNT_PASSWORD` (от 8 до 128 символов). Используйте отдельный адрес. При повторном запуске пароль существующего администратора не меняется.
- При пустом `JWT_SECRET_KEY` приложение генерирует случайный ключ при каждом старте. Чтобы токены оставались действительными после перезапуска, задайте собственный постоянный секрет. Не публикуйте `.env`.
- Compose использует внутренний адрес `postgres:5432`. Порт БД на хост не публикуется. При необходимости задайте `POSTGRES_PASSWORD` до создания тома, используя буквы и цифры. Смена переменной не меняет пароль в существующей базе.

После изменения `.env` повторите `docker compose up --build`.

## Остановка и данные

Остановите контейнеры с сохранением данных PostgreSQL.

```bash
docker compose down
```

**Команда `docker compose down -v` удаляет том вместе со всеми локальными данными магазина.** Используйте её только для намеренного сброса базы.

## Основные маршруты

Префикс всех маршрутов в таблице — `/api/v1`. Параметры, модели и примеры запросов доступны в Swagger и [DOCS.md](DOCS.md).

| Назначение | Методы и пути |
|---|---|
| Авторизация | `POST /auth/register`, `/auth/login`, `/auth/refresh`, `/auth/change-password`, `/auth/logout` |
| Профиль и просмотры | `GET /users/me`, `GET /me/product-views` |
| Каталог | `GET /products`, `GET /products/{product_id}`, `GET /categories` |
| Управление каталогом | `POST /products`, `POST /categories`, `PATCH` и `DELETE` по идентификатору |
| Отзывы | `GET` и `POST /products/{product_id}/reviews`, `PATCH` и `DELETE /reviews/{review_id}` |
| Корзина | `POST`, `GET`, `DELETE /cart`, `POST /cart/items`, `PATCH` и `DELETE /cart/items/{item_id}`, `POST /cart/merge` |
| Акции и скидки | `GET /promotions`, `GET /me/order-promotions`, `GET` и `POST /admin/order-promotions` |
| Заказы | `POST /orders`, `GET /orders`, `GET /orders/{order_id}` |
| Заказы администратора | `GET /admin/orders`, `GET /admin/orders/{order_id}`, `PATCH /admin/orders/{order_id}/status` |

Гость получает `guest_token` при создании корзины и передаёт его в заголовке `X-Cart-Token` при следующих запросах, включая оформление заказа.

## Тесты

Для локальной разработки нужны uv и Python 3.14. uv может загрузить интерпретатор автоматически. Выполняйте команды из корня проекта.

```bash
uv sync --dev --locked
uv run pytest
```

Для интеграционных, API- и E2E-тестов нужен запущенный Docker. Testcontainers поднимает один PostgreSQL 17 на весь прогон. База магазина не используется. Предварительно запускать Compose не нужно.

```bash
uv run pytest services/app/tests/unit
uv run pytest services/app/tests/api/e2e
uv run ruff check .
uv run ruff format --check .
```

Первая команда выполняет модульные тесты без Docker. Вторая проверяет сквозной сценарий через HTTP с реальными JWT, корзиной, скидками, заказами и сменой статуса.

## Test Coverage

<!-- COVERAGE:START -->
**Общее покрытие — 95.0%**
<!-- COVERAGE:END -->

Метрика учитывает выполненные строки и проверенные ветви кода приложения. Пропущенные строки видны в столбце `Missing`. Для обновления показателя запустите весь набор тестов. Оператор `&&` запускает обновление README только после успешного прогона.

```bash
uv run pytest --cov=app --cov-report=term-missing --cov-report=xml:coverage.xml --no-cov-on-fail && uv run python scripts/update_readme_coverage.py
```

## Миграции и локальная разработка

При стандартном запуске миграции применяются автоматически. Для проверки схемы в работающем Compose выполните `docker compose exec api alembic check`.

Для запуска API вне Docker укажите в `.env` переменную `DATABASE_URL` с адресом отдельной локальной PostgreSQL в формате `postgresql+asyncpg://user:password@localhost:5432/database`. Затем выполните команды ниже.

```bash
uv run alembic upgrade head
uv run alembic current
uv run alembic check
uv run uvicorn app.main:app --app-dir services/app/src --reload
```

## Стек и структура

Python 3.14, FastAPI, Pydantic, Uvicorn, SQLAlchemy Async, asyncpg, PostgreSQL 17, Alembic, uv, Docker Compose. Тесты используют pytest, pytest-asyncio, pytest-cov, HTTPX и Testcontainers.

PostgreSQL обеспечивает транзакции, ограничения целостности и блокировки строк при параллельном оформлении заказов. В тестах используется тот же движок. Другие базы данных для запуска не нужны.

```text
services/app/
├── src/app/
│   ├── api/v1/          HTTP-маршруты
│   ├── core/            настройки
│   ├── models/          таблицы SQLAlchemy
│   ├── schemas/         модели Pydantic
│   ├── services/        бизнес-логика
│   ├── repositories/    запросы к БД
│   └── migrations/      ревизии Alembic
└── tests/
    ├── unit/
    ├── integration/
    └── api/e2e/
```
