from abc import ABC, abstractmethod


class TaskQueue(ABC):
    @abstractmethod
    async def enqueue(self, task_id: str) -> None: ...

    @abstractmethod
    async def dequeue(self) -> str: ...
