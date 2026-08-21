# Remnabot — Phase 1: пункты 1–12

Пакет переводит текущий бот с SQLite на PostgreSQL и создаёт базовую коммерческую схему,
не ломая существующую Remnawave-логику.

## 1. Зафиксировать рабочую версию

    git status
    git add -A
    git commit -m "chore: snapshot before commercial database refactor"
    git switch -c feat/commercial-db

Сделать копию SQLite:

    cp app.db app.db.backup-$(date +%Y%m%d-%H%M%S)

## 2. Применить файлы пакета

Заменить:
- requirements.txt
- .env.example
- app/config.py
- app/db/base.py
- app/db/repo.py
- app/db/session.py
- app/main.py
- Dockerfile
- docker-compose.yml
- alembic.ini

Удалить старый файл:

    rm app/db/models.py

Создать/скопировать:
- app/db/models/
- app/db/repositories/
- migrations/
- scripts/

## 3. Патч app/services/users.py

Содержимое двух методов находится в PATCH_USER_SERVICE.txt.

Это обязательно, потому что commit() вынесен из repository в service layer.

## 4. Обновить .env

Не затирать существующие токены.

Добавить:

    POSTGRES_DB=remnabot
    POSTGRES_USER=remnabot
    POSTGRES_PASSWORD=<длинный случайный пароль>
    DATABASE_URL=postgresql+asyncpg://remnabot:<тот же пароль>@postgres:5432/remnabot
    LEGACY_SQLITE_URL=sqlite+aiosqlite:///./app.db

Оставить существующие:
- BOT_TOKEN
- REMNAWAVE_BASE_URL
- REMNAWAVE_API_KEY
- REMNAWAVE_INTERNAL_SQUAD_UUID
- ADMIN_IDS

## 5. Остановить старый контейнер

    docker compose down

НЕ использовать `docker compose down -v`.

## 6. Собрать и поднять PostgreSQL

    docker compose build
    docker compose up -d postgres
    docker compose ps

postgres должен быть healthy.

## 7. Применить Alembic

    docker compose run --rm bot alembic upgrade head
    docker compose run --rm bot alembic current

Ожидается:

    20260807_0001 (head)

## 8. Перенести старую SQLite

Так как production Compose больше не монтирует весь проект в контейнер,
одноразово монтируем только старую БД:

    docker compose run --rm       -v "$PWD/app.db:/app/app.db:ro"       bot python -m scripts.migrate_sqlite_to_postgres

Скрипт переносит:
- users
- devices
- admin_action_logs

Он не удаляет app.db.

## 9. Создать тестовые тарифы

    docker compose run --rm bot python -m scripts.seed_plans

Цены хранятся в копейках:
- 19900 = 199 ₽
- 49900 = 499 ₽
- 149900 = 1499 ₽

## 10. Сверить данные

PostgreSQL:

    docker compose exec postgres       psql -U remnabot -d remnabot       -c "SELECT COUNT(*) AS users FROM users;"

    docker compose exec postgres       psql -U remnabot -d remnabot       -c "SELECT COUNT(*) AS devices FROM devices;"

SQLite:

    sqlite3 app.db "SELECT COUNT(*) FROM users;"
    sqlite3 app.db "SELECT COUNT(*) FROM devices;"

Количество должно совпасть.

## 11. Запустить бот

    docker compose up -d bot
    docker compose logs -f --tail=100 bot

## 12. Smoke test

Проверить:
- /start
- существующего пользователя
- нового пользователя
- синхронизацию с Remnawave
- устройства
- admin-поиск
- рестарт:

    docker compose restart bot

После рестарта данные должны оставаться в PostgreSQL.

## Дополнительная проверка архитектуры

В repositories не должно быть commit():

    grep -R "commit()" app/db/repositories app/db/repo.py

Вывод должен быть пустым.

## После успешной проверки

    git add -A
    git commit -m "refactor(db): move commercial data layer to PostgreSQL"

Старый app.db не удалять до следующего этапа и отдельного backup.

## Почему legacy-поля пока остались в users

Текущий UserService напрямую использует:
- remnawave_user_id
- subscription_uuid
- traffic_limit_bytes
- device_limit
- expires_at

Поэтому они сохранены как переходный слой. Новая таблица subscriptions уже создана,
но переключение бизнес-логики на неё будет следующим этапом.
