import asyncio
import logging
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import Any, Callable

logger = logging.getLogger(__name__)


class ProcessRunner:
    """Пул процессов для тяжёлых CPU-задач (TensorFlow, PyTorch, MediaPipe).

    "spawn" безопаснее "fork" для TF/PyTorch и многопоточного родителя.
    Процессы создаются лениво при первом запуске. Если дочерний процесс упал
    (например, нехватка памяти), пул пересоздаётся.
    """

    def __init__(self, max_workers: int, initializer: Callable[[], None] | None = None) -> None:
        self._max_workers = max_workers
        self._initializer = initializer
        self._pool = self._create()

    def _create(self) -> ProcessPoolExecutor:
        return ProcessPoolExecutor(
            max_workers=self._max_workers,
            mp_context=multiprocessing.get_context("spawn"),
            initializer=self._initializer,
        )

    async def run(self, fn: Callable[..., Any], *args: Any) -> Any:
        pool = self._pool
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(pool, fn, *args)
        except BrokenProcessPool:
            if self._pool is pool:
                logger.error("Process pool is broken, recreating")
                self._pool = self._create()
                pool.shutdown(wait=False)
            raise

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
