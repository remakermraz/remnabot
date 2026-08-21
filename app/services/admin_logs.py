from __future__ import annotations

import re
from collections import deque
from pathlib import Path

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AdminActionLog, OutboxEvent


LOG_DIR = Path("/app/logs")

_SECRET_PATTERNS = (
    (
        re.compile(
            r"(Authorization\s*[:=]\s*Bearer\s+)"
            r"[A-Za-z0-9._~+/=-]+",
            re.IGNORECASE,
        ),
        r"\1***",
    ),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|token|password|secret)"
            r"\s*[:=]\s*[^\s,;]+"
        ),
        r"\1=***",
    ),
    (
        re.compile(
            r"(https?://[^\s?]+)\?[^\s\"']+"
        ),
        r"\1?***",
    ),
)

_LOG_LINE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2} "
    r"\d{2}:\d{2}:\d{2},\d{3} "
    r"\| (DEBUG|INFO|WARNING|ERROR|CRITICAL) \|"
)


class AdminLogsService:
    def __init__(
        self,
        session: AsyncSession,
    ) -> None:
        self.session = session

    @staticmethod
    def _sanitize(text: str) -> str:
        result = text

        for pattern, replacement in _SECRET_PATTERNS:
            result = pattern.sub(
                replacement,
                result,
            )

        return result

    @staticmethod
    def _tail(
        path: Path,
        *,
        lines: int = 200,
    ) -> list[str]:
        if not path.exists():
            return []

        try:
            with path.open(
                "r",
                encoding="utf-8",
                errors="replace",
            ) as file:
                return list(
                    deque(
                        file,
                        maxlen=lines,
                    )
                )
        except OSError:
            return []

    @staticmethod
    def _extract_error_blocks(
        lines: list[str],
        *,
        max_blocks: int = 5,
    ) -> list[str]:
        blocks: list[list[str]] = []
        current: list[str] | None = None

        for line in lines:
            match = _LOG_LINE_RE.match(line)

            if match:
                level = match.group(1)

                if level in ("ERROR", "CRITICAL"):
                    if current:
                        blocks.append(current)

                    current = [line]
                    continue

                if current:
                    blocks.append(current)
                    current = None

                continue

            if current is not None:
                current.append(line)

        if current:
            blocks.append(current)

        return [
            "".join(block)
            for block in blocks[-max_blocks:]
        ]

    def application_log(
        self,
        component: str,
        *,
        lines: int = 35,
        errors_only: bool = False,
    ) -> str:
        if component not in (
            "bot",
            "worker",
        ):
            raise ValueError(
                "Неизвестный компонент"
            )

        raw_lines = self._tail(
            LOG_DIR / f"{component}.log",
            lines=500 if errors_only else max(lines * 4, 100),
        )

        if errors_only:
            blocks = self._extract_error_blocks(
                raw_lines,
                max_blocks=5,
            )

            if not blocks:
                return "Ошибок пока нет."

            text = "\n\n".join(blocks)

            return self._sanitize(
                text
            ).strip()

        raw_lines = raw_lines[-lines:]

        if not raw_lines:
            return "Записей пока нет."

        return self._sanitize(
            "".join(raw_lines)
        ).strip()

    async def admin_actions(
        self,
        *,
        limit: int = 20,
    ) -> list[AdminActionLog]:
        result = await self.session.execute(
            select(AdminActionLog)
            .order_by(
                desc(AdminActionLog.created_at)
            )
            .limit(limit)
        )

        return list(
            result.scalars().all()
        )

    async def broadcast_errors(
        self,
        *,
        limit: int = 20,
    ) -> list[OutboxEvent]:
        result = await self.session.execute(
            select(OutboxEvent)
            .where(
                OutboxEvent.event_type
                == "admin_broadcast_message",
                OutboxEvent.status.in_(
                    (
                        "blocked",
                        "failed",
                    )
                ),
            )
            .order_by(
                desc(OutboxEvent.processed_at),
                desc(OutboxEvent.created_at),
            )
            .limit(limit)
        )

        return list(
            result.scalars().all()
        )
