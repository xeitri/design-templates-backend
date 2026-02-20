from __future__ import annotations

from typing import Optional

from pydantic import BaseModel

from app.api.schemas.template import TemplateOut


class SearchRequest(BaseModel):
    query: str
    limit: int = 20
    source: Optional[str] = None    # filter by source
    category: Optional[str] = None  # filter by category


class SearchResult(BaseModel):
    score: float
    template: TemplateOut


class SearchResponse(BaseModel):
    results: list[SearchResult]
    total: int
    query: str
