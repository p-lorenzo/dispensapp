import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from ..events import broker
from .deps import CurrentUser, DbSession

router = APIRouter(prefix="/api", tags=["events"])

HEARTBEAT_SECONDS = 25


@router.get("/events")
async def events(request: Request, user: CurrentUser, session: DbSession) -> StreamingResponse:
    """SSE stream of change notifications; clients refetch what they display."""

    household_id, user_id = user.household_id, user.id
    # The stream stays open for hours: do not hold a pooled connection meanwhile.
    session.close()

    async def stream() -> AsyncIterator[str]:
        sub = broker.subscribe(household_id, user_id)
        try:
            yield "retry: 5000\n\n"
            while not await request.is_disconnected():
                try:
                    message = await asyncio.wait_for(sub.queue.get(), HEARTBEAT_SECONDS)
                    if message is None:
                        return
                    yield f"event: change\ndata: {message}\n\n"
                except TimeoutError:
                    yield ": ping\n\n"
        finally:
            broker.unsubscribe(sub)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
