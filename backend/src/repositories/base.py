from abc import ABC, abstractmethod
from datetime import datetime

from src.domain.models import Task


class TaskRepository(ABC):
    @abstractmethod
    async def add(self, task: Task) -> None: ...

    @abstractmethod
    async def get(self, task_id: str) -> Task | None: ...

    @abstractmethod
    async def update(self, task_id: str, **fields) -> Task: ...

    @abstractmethod
    async def delete(self, task_id: str) -> None: ...

    @abstractmethod
    async def list_finished_before(self, cutoff: datetime) -> list[Task]: ...
