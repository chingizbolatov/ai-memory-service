from __future__ import annotations

from fastapi import APIRouter

from src.db import get_pool
from src.models import SearchRequest, SearchResponse

router = APIRouter()


@router.post("/search", response_model=SearchResponse)
async def search_memories(req: SearchRequest):
    # v0: no memories extracted yet, return empty results.
    # v1+ will add structured search here.
    return SearchResponse(results=[])
