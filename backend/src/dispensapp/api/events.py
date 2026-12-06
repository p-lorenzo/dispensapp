import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from ..events import broker
from .deps import CurrentUser

router = APIRouter(prefix="/api", tags=["events"])

HEARTBEAT_SECONDS = 25


@router.get("/events")
async def events(request: Request, _user: CurrentUser) -> StreamingResponse:
    """SSE stream of change notifications; clients refetch what they display."""

    async def stream() -> AsyncIterator[str]:
        sub = broker.subscribe()
        try:
            yield "retry: 5000\n\n"
            while not await request.is_disconnected():
                try:
                    message = await asyncio.wait_for(sub.queue.get(), HEARTBEAT_SECONDS)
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
