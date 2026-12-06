"""In-process change broadcast for Server-Sent Events.

Endpoints are sync (they run in the threadpool), so publishing hands the message
to each subscriber's event loop with call_soon_threadsafe. A single uvicorn
worker is assumed; that is enough for a two-person household.
"""

import asyncio
import json
import threading
from dataclasses import dataclass


@dataclass(eq=False)
class _Subscriber:
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[str]


class Broker:
    def __init__(self) -> None:
        self._subs: set[_Subscriber] = set()
        self._lock = threading.Lock()

    def subscribe(self) -> _Subscriber:
        sub = _Subscriber(asyncio.get_running_loop(), asyncio.Queue(maxsize=100))
        with self._lock:
            self._subs.add(sub)
        return sub

    def unsubscribe(self, sub: _Subscriber) -> None:
        with self._lock:
            self._subs.discard(sub)

    def publish(self, topic: str, **data: object) -> None:
        message = json.dumps({"topic": topic, **data})
        with self._lock:
            subs = list(self._subs)
        for sub in subs:
            sub.loop.call_soon_threadsafe(self._offer, sub.queue, message)

    @staticmethod
    def _offer(queue: asyncio.Queue[str], message: str) -> None:
        # A stalled client only loses notifications; it refetches on reconnect.
        if not queue.full():
            queue.put_nowait(message)


broker = Broker()
