"""Необязательные модули конвейера (тип гитары, vision) с единым поведением при сбоях."""

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from src.media.pool import ProcessRunner

logger = logging.getLogger(__name__)


@dataclass
class Outcome:
    status: str  # ok | unavailable | failed | timeout
    value: Any = None
    reason: str = ""
    info: dict | None = None  # краткая статистика для notes.json

    @property
    def ok(self) -> bool:
        return self.status == "ok"


class SideModule:
    """Запускает функцию в отдельном процессе; любая ошибка превращается в Outcome, а не в падение задачи."""

    def __init__(
        self,
        name: str,
        runner: ProcessRunner,
        fn: Callable[..., Any],
        args: Callable[[Path, str], tuple],
        timeout: float,
        available: tuple[bool, str],
        summarize: Callable[[Any], dict] | None = None,
    ) -> None:
        self.name = name
        self._runner = runner
        self._fn = fn
        self._args = args
        self._timeout = timeout
        self._available = available
        self._summarize = summarize

    @property
    def available(self) -> tuple[bool, str]:
        return self._available

    async def run(self, video: Path, head_side: str = "left") -> Outcome:
        ok, reason = self._available
        if not ok:
            return Outcome("unavailable", reason=reason)
        try:
            value = await asyncio.wait_for(
                self._runner.run(self._fn, *self._args(video, head_side)), self._timeout
            )
        except asyncio.TimeoutError:
            logger.error("%s timed out", self.name)
            return Outcome("timeout", reason=f"{self.name} took longer than {self._timeout:.0f}s")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("%s failed", self.name)
            return Outcome("failed", reason=f"{type(exc).__name__}: {exc}"[:300])
        info = self._summarize(value) if self._summarize else None
        return Outcome("ok", value=value, info=info)

    def close(self) -> None:
        self._runner.close()
