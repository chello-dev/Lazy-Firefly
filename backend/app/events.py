"""In-memory pub/sub for batch progress, consumed by the SSE endpoint."""

import asyncio
from collections import defaultdict

_subscribers: dict[int, set[asyncio.Queue]] = defaultdict(set)


def publish(batch_id: int, event: str, **data) -> None:
    for queue in list(_subscribers[batch_id]):
        queue.put_nowait({"event": event, **data})


def subscribe(batch_id: int) -> asyncio.Queue:
    queue: asyncio.Queue = asyncio.Queue()
    _subscribers[batch_id].add(queue)
    return queue


def unsubscribe(batch_id: int, queue: asyncio.Queue) -> None:
    _subscribers[batch_id].discard(queue)
