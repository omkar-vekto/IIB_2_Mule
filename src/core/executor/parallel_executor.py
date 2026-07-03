from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")


class ParallelExecutor:
    def __init__(self, max_concurrency: int = 5) -> None:
        self._semaphore = asyncio.Semaphore(max_concurrency)

    async def run(self, jobs: list[Callable[[], Awaitable[T]]]) -> list[T]:
        async def guarded(job: Callable[[], Awaitable[T]]) -> T:
            async with self._semaphore:
                return await job()

        return await asyncio.gather(*(guarded(job) for job in jobs))
