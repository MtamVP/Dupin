"""In-process async Live SSE Event Hub for real-time Dupin Agent -> Dashboard updates."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from typing import Any, AsyncIterator
import uuid


class LiveEventHub:
    """Broadcasts typed workspace/global events to active SSE subscribers."""

    def __init__(self) -> None:
        self._subscribers: set[tuple[str, asyncio.Queue[dict[str, Any]]]] = set()

    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def publish(
        self,
        event_type: str,
        payload: dict[str, Any] | None = None,
        workspace_id: str = "",
    ) -> dict[str, Any]:
        """Publish an event to all matching SSE queues without blocking callers."""
        ws_clean = str(workspace_id or "").strip()
        event = {
            "id": uuid.uuid4().hex[:12],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "type": str(event_type or "message"),
            "workspace_id": ws_clean,
            "payload": dict(payload or {}),
        }
        for ws_filter, queue in list(self._subscribers):
            if ws_filter and ws_clean and ws_filter != ws_clean:
                continue
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass
        return event

    async def stream(
        self,
        workspace_id: str = "",
        keepalive_seconds: float = 20.0,
    ) -> AsyncIterator[str]:
        """Yield Server-Sent Events lines (`event: ...\\ndata: ...\\n\\n`) with periodic keepalives."""
        ws_filter = str(workspace_id or "").strip()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        entry = (ws_filter, queue)
        self._subscribers.add(entry)
        try:
            yield f"event: connected\ndata: {json.dumps({'workspace_id': ws_filter, 'status': 'live'})}\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=keepalive_seconds)
                    ev_type = ev["type"]
                    yield f"event: {ev_type}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            self._subscribers.discard(entry)


live_event_hub = LiveEventHub()
