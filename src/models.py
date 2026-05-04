from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Any


# --- Request models ---

class Message(BaseModel):
    role: str
    content: str
    name: str | None = None


class TurnRequest(BaseModel):
    session_id: str
    user_id: str | None = None
    messages: list[Message] = Field(min_length=1)
    timestamp: str | None = None
    metadata: dict[str, Any] | None = None


class RecallRequest(BaseModel):
    session_id: str
    user_id: str | None = None
    query: str
    max_tokens: int = 2000


class SearchRequest(BaseModel):
    user_id: str | None = None
    query: str
    limit: int = Field(default=10, ge=1, le=100)
    session_id: str | None = None


# --- Response models ---

class TurnResponse(BaseModel):
    id: str


class Citation(BaseModel):
    turn_id: str
    score: float
    snippet: str


class RecallResponse(BaseModel):
    context: str
    citations: list[Citation]


class SearchResult(BaseModel):
    content: str
    score: float
    session_id: str
    timestamp: str
    metadata: dict[str, Any]


class SearchResponse(BaseModel):
    results: list[SearchResult]


class MemoryOut(BaseModel):
    id: str
    session_id: str
    scope: str
    type: str
    subject: str
    predicate: str
    value: str
    confidence: float
    evidence: str
    source_turn: str
    supersedes: str | None
    active: bool
    created_at: str
    updated_at: str


class MemoriesResponse(BaseModel):
    memories: list[MemoryOut]
