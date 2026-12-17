"""In-process change broadcast for Server-Sent Events.

Endpoints are sync (they run in the threadpool), so publishing hands the message
to each subscriber's event loop with call_soon_threadsafe. A single uvicorn
worker is assumed; that is enough for a few households.
"""

import asyncio
import json
import threading
from dataclasses import dataclass

from sqlmodel import Session

from .tenancy import current_household


@dataclass(eq=False)
class _Subscriber:
    loop: asyncio.AbstractEventLoop
    # None asks the stream to end, so the client reconnects with its current access.
    queue: asyncio.Queue[str | None]
    household_id: int
    user_id: int


class Broker:
    def __init__(self) -> None:
        self._subs: set[_Subscriber] = set()
        self._lock = threading.Lock()

    def subscribe(self, household_id: int, user_id: int) -> _Subscriber:
        sub = _Subscriber(asyncio.get_running_loop(), asyncio.Queue(maxsize=100), household_id, user_id)
        with self._lock:
            self._subs.add(sub)
        return sub

    def unsubscribe(self, sub: _Subscriber) -> None:
        with self._lock:
            self._subs.discard(sub)

    def publish(self, household_id: int, topic: str, **data: object) -> None:
        message = json.dumps({"topic": topic, **data})
        with self._lock:
            subs = [s for s in self._subs if s.household_id == household_id]
        for sub in subs:
            sub.loop.call_soon_threadsafe(self._offer, sub.queue, message)

    def disconnect(self, user_ids: set[int]) -> None:
        """End the streams of users whose access changed (moved, disabled)."""
        with self._lock:
            subs = [s for s in self._subs if s.user_id in user_ids]
        for sub in subs:
            sub.loop.call_soon_threadsafe(self._offer, sub.queue, None)

    @staticmethod
    def _offer(queue: asyncio.Queue[str | None], message: str | None) -> None:
        # A stalled client only loses notifications; it refetches on reconnect.
        if not queue.full():
            queue.put_nowait(message)


broker = Broker()


def publish(session: Session, topic: str, **data: object) -> None:
    """Notify the members of the household this session works on."""
    broker.publish(current_household(session).id, topic, **data)
