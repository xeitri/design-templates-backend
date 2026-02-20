"""
Qdrant vector store client.

Collection schema
─────────────────
vector: 768-dim float (nomic-embed-text via Ollama)
payload:
  template_id  : str (UUID)
  source       : str
  title        : str
  category     : str | None
  tags         : list[str]
  ai_desc_json : dict  (full AI description)
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from loguru import logger
from qdrant_client import AsyncQdrantClient
from qdrant_client.http.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PointStruct,
    VectorParams,
)

from app.core.config import settings


# ─────────────────────────────────────────────────────────────────────────────
# Singleton client
# ─────────────────────────────────────────────────────────────────────────────

_client: AsyncQdrantClient | None = None


def get_qdrant() -> AsyncQdrantClient:
    global _client
    if _client is None:
        _client = AsyncQdrantClient(
            host=settings.QDRANT_HOST,
            port=settings.QDRANT_PORT,
        )
    return _client


# ─────────────────────────────────────────────────────────────────────────────
# Collection bootstrap
# ─────────────────────────────────────────────────────────────────────────────


async def ensure_collection() -> None:
    client = get_qdrant()
    collections = await client.get_collections()
    names = [c.name for c in collections.collections]
    col = settings.QDRANT_COLLECTION_TEMPLATES

    if col not in names:
        await client.create_collection(
            collection_name=col,
            vectors_config=VectorParams(
                size=settings.QDRANT_VECTOR_SIZE,
                distance=Distance.COSINE,
            ),
        )
        logger.info(f"Qdrant: created collection '{col}'")
    else:
        logger.debug(f"Qdrant: collection '{col}' already exists")


# ─────────────────────────────────────────────────────────────────────────────
# Embeddings via Ollama
# ─────────────────────────────────────────────────────────────────────────────


async def embed_text(text: str) -> list[float]:
    """Call Ollama /api/embeddings and return a float vector."""
    async with httpx.AsyncClient(timeout=settings.OLLAMA_TIMEOUT) as client:
        resp = await client.post(
            f"{settings.OLLAMA_BASE_URL}/api/embeddings",
            json={"model": settings.OLLAMA_EMBED_MODEL, "prompt": text},
        )
        resp.raise_for_status()
        return resp.json()["embedding"]


def _desc_to_text(ai_desc: dict) -> str:
    """Flatten AI description JSON into a single string for embedding."""
    parts: list[str] = []
    for key in ("title", "description", "style", "use_cases", "keywords"):
        val = ai_desc.get(key)
        if val:
            if isinstance(val, list):
                parts.append(", ".join(str(v) for v in val))
            else:
                parts.append(str(val))
    colors = ai_desc.get("colors", [])
    if colors:
        parts.append("colors: " + ", ".join(colors))
    elements = ai_desc.get("elements", [])
    if elements:
        parts.append("elements: " + ", ".join(elements))
    return " | ".join(parts)


# ─────────────────────────────────────────────────────────────────────────────
# Upsert / Search
# ─────────────────────────────────────────────────────────────────────────────


async def upsert_template(
    template_id: str | uuid.UUID,
    ai_description: dict,
    payload: dict[str, Any],
) -> str:
    """Embed AI description and upsert into Qdrant. Returns point id (str UUID)."""
    text = _desc_to_text(ai_description)
    vector = await embed_text(text)

    point_id = str(uuid.uuid4())
    point = PointStruct(
        id=point_id,
        vector=vector,
        payload={
            "template_id": str(template_id),
            **payload,
            "ai_desc_json": ai_description,
        },
    )

    client = get_qdrant()
    await client.upsert(
        collection_name=settings.QDRANT_COLLECTION_TEMPLATES,
        points=[point],
    )
    logger.debug(f"Qdrant: upserted template {template_id} as point {point_id}")
    return point_id


async def search_templates(
    query_text: str,
    limit: int = 20,
    source_filter: str | None = None,
    category_filter: str | None = None,
) -> list[dict]:
    """Semantic search. Returns list of payload dicts with score."""
    vector = await embed_text(query_text)

    conditions: list[FieldCondition] = []
    if source_filter:
        conditions.append(
            FieldCondition(key="source", match=MatchValue(value=source_filter))
        )
    if category_filter:
        conditions.append(
            FieldCondition(key="category", match=MatchValue(value=category_filter))
        )

    search_filter = Filter(must=conditions) if conditions else None

    client = get_qdrant()
    results = await client.search(
        collection_name=settings.QDRANT_COLLECTION_TEMPLATES,
        query_vector=vector,
        limit=limit,
        query_filter=search_filter,
        with_payload=True,
    )

    return [
        {"score": hit.score, "template_id": hit.payload.get("template_id"), **hit.payload}
        for hit in results
    ]


async def delete_template_point(qdrant_id: str | uuid.UUID) -> None:
    client = get_qdrant()
    await client.delete(
        collection_name=settings.QDRANT_COLLECTION_TEMPLATES,
        points_selector=[str(qdrant_id)],
    )
