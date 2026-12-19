"""P4-T07 SSE request/event contract (PRD §7.7 FR-UI-2, §8–9).

``POST /chat`` takes a ``ChatRequest`` and returns a ``text/event-stream``
of status events followed by exactly one terminal event — ``answer`` (only
after every verification policy and citation resolution passed), ``refusal``
(no answer text), or ``failure`` (no answer text). Answer tokens never
stream: the ``answer`` event carries the complete display-safe payload.

``sse_format`` is the single wire formatter: one ``event:`` line, one
``data:`` line of compact single-line JSON (deterministic key order), one
blank line — the frame shape every client (and every test) parses.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

__all__ = [
    "ChatRequest",
    "STATUS_STAGES",
    "TERMINAL_EVENTS",
    "SSE_MEDIA_TYPE",
    "sse_format",
]

# Progress stages emitted before the terminal event, in stream order.
STATUS_STAGES = ("rewriting", "retrieving", "reranking", "answering", "verifying")
# Exactly one of these is emitted, always last.
TERMINAL_EVENTS = ("answer", "refusal", "failure")

SSE_MEDIA_TYPE = "text/event-stream"


class ChatRequest(BaseModel):
    """``POST /chat`` body (PRD line 191): collection, conversation, question,
    optional document subset. Ownership/scope are validated by the router."""

    collection_id: int
    conversation_id: int
    question: str = Field(min_length=1)
    doc_ids: list[int] | None = None


def sse_format(event: str, data: dict[str, Any]) -> str:
    """One SSE frame: named event + single-line deterministic JSON data."""
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n"