from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path


LOG_DIR = Path(
    os.getenv("REMNABOT_LOG_DIR", "/app/logs")
)


def setup_logging(
    component: str = "bot",
) -> None:
    """
    Логирование одновременно в stdout и файл:

        /app/logs/bot.log
        /app/logs/worker.log

    Ротация:
        5 MB x 3 архива.

    В production-логах сохраняем:
        INFO
        WARNING
        ERROR
        CRITICAL

    Шумные DEBUG-логи HTTP/SQL библиотек отключены.
    """

    LOG_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    level = logging.INFO

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | "
        "%(name)s | %(message)s"
    )

    root = logging.getLogger()
    root.setLevel(level)

    # Не накапливаем handlers при повторной инициализации.
    for handler in list(root.handlers):
        root.removeHandler(handler)

    console = logging.StreamHandler()
    console.setLevel(level)
    console.setFormatter(formatter)
    root.addHandler(console)

    file_handler = RotatingFileHandler(
        LOG_DIR / f"{component}.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    # ---------------------------------------------------------
    # Шумные сторонние библиотеки
    # ---------------------------------------------------------

    # SQLAlchemy
    logging.getLogger(
        "sqlalchemy.engine"
    ).setLevel(logging.WARNING)

    logging.getLogger(
        "sqlalchemy.engine.Engine"
    ).setLevel(logging.WARNING)

    logging.getLogger(
        "sqlalchemy.pool"
    ).setLevel(logging.WARNING)

    # HTTPX / HTTPCore
    logging.getLogger(
        "httpx"
    ).setLevel(logging.WARNING)

    logging.getLogger(
        "httpcore"
    ).setLevel(logging.WARNING)

    logging.getLogger(
        "httpcore.connection"
    ).setLevel(logging.WARNING)

    logging.getLogger(
        "httpcore.http11"
    ).setLevel(logging.WARNING)

    # Aiogram оставляем на INFO:
    # запуск polling, обработка updates и реальные ошибки будут видны.
    logging.getLogger(
        "aiogram"
    ).setLevel(logging.INFO)
