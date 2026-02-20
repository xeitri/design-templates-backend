"""Vector + text search endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.api.schemas.search import SearchRequest, SearchResponse, SearchResult
from app.api.schemas.template import TemplateOut
from app.core import qdrant as qdrant_svc
from app.core import storage as store
from app.core.models import Template

router = APIRouter(prefix="/search", tags=["search"])


def _enrich(t: Template) -> TemplateOut:
    out = TemplateOut.model_validate(t)
    if t.preview_path:
        out.preview_url = store.file_url(t.preview_path)
    if t.original_file_path:
        out.file_url = store.file_url(t.original_file_path)
    return out


@router.post("", response_model=SearchResponse)
async def semantic_search(
    req: SearchRequest,
    db: AsyncSession = Depends(get_session),
):
    """
    Semantic vector search over AI descriptions.
    Query is embedded via Ollama nomic-embed-text and searched in Qdrant.
    """
    try:
        hits = await qdrant_svc.search_templates(
            query_text=req.query,
            limit=req.limit,
            source_filter=req.source,
            category_filter=req.category,
        )
    except Exception as e:
        logger.error(f"Qdrant search failed: {e}")
        raise HTTPException(500, detail=f"Search service error: {e}")

    results: list[SearchResult] = []
    for hit in hits:
        raw_id = hit.get("template_id")
        if not raw_id:
            continue
        try:
            tid = uuid.UUID(raw_id)
        except ValueError:
            continue

        template = await db.get(Template, tid)
        if template:
            results.append(
                SearchResult(score=hit["score"], template=_enrich(template))
            )

    return SearchResponse(results=results, total=len(results), query=req.query)
