#!/usr/bin/env python3
"""
AI Description Worker — runs locally on PC.

Finds templates with ai_desc_status = 'pending' (or 'failed'),
sends their preview image to local Ollama (Gemma 3 12B),
saves the JSON description to PostgreSQL, then indexes it in Qdrant.

Graceful shutdown:
  • Ctrl+C / SIGINT / SIGTERM sets a stop flag.
  • The current item finishes being reset to 'pending' before exit.
  • On next run, that item will be picked up again.

Usage:
  python scripts/ai_worker.py
  python scripts/ai_worker.py --batch 5            # process 5 items then exit
  python scripts/ai_worker.py --source my_designs  # filter by source
  python scripts/ai_worker.py --retry-failed       # also retry 'failed' items

Requirements: pip install -r requirements-worker.txt
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import re
import signal
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx

# ── Allow running from repo root ──────────────────────────────────────────────
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass  # python-dotenv optional

from loguru import logger
import asyncpg
from qdrant_client import AsyncQdrantClient
from qdrant_client.http.models import (
    Distance,
    FieldCondition,
    Filter,
    PointStruct,
    VectorParams,
)

# ─────────────────────────────────────────────────────────────────────────────
# Config from env
# ─────────────────────────────────────────────────────────────────────────────

DATABASE_URL: str = os.getenv(
    "DATABASE_URL",
    "postgresql://dtb_user:dtb_password@localhost:5432/design_templates",
).replace("postgresql+asyncpg://", "postgresql://")

QDRANT_HOST: str = os.getenv("QDRANT_HOST", "localhost")
QDRANT_PORT: int = int(os.getenv("QDRANT_PORT", "6333"))
QDRANT_COLLECTION: str = os.getenv("QDRANT_COLLECTION_TEMPLATES", "templates")
QDRANT_VECTOR_SIZE: int = int(os.getenv("QDRANT_VECTOR_SIZE", "768"))

OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "gemma3:12b")
OLLAMA_EMBED_MODEL: str = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
OLLAMA_TIMEOUT: int = int(os.getenv("OLLAMA_TIMEOUT", "180"))

STORAGE_PATH: Path = Path(os.getenv("STORAGE_PATH", str(ROOT / "storage")))

SLEEP_BETWEEN_ITEMS: float = float(os.getenv("WORKER_SLEEP_BETWEEN", "1.0"))
SLEEP_WHEN_EMPTY: float = float(os.getenv("WORKER_SLEEP_EMPTY", "30.0"))

UTC = timezone.utc

# ─────────────────────────────────────────────────────────────────────────────
# Shutdown flag
# ─────────────────────────────────────────────────────────────────────────────

_stop = asyncio.Event()
_current_template_id: str | None = None


def _handle_signal(sig, frame):
    logger.warning(f"Signal {sig} received — finishing current item then stopping…")
    _stop.set()


signal.signal(signal.SIGINT, _handle_signal)
signal.signal(signal.SIGTERM, _handle_signal)

# ─────────────────────────────────────────────────────────────────────────────
# Ollama helpers
# ─────────────────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are a professional design template analyst.
Analyze the design template image and return ONLY valid JSON — no other text.

JSON schema:
{
  "title": "short descriptive title (5-10 words)",
  "description": "1-3 sentence description of the template",
  "style": "design style keywords (e.g. modern, minimalist, corporate)",
  "colors": ["primary color", "secondary color"],
  "elements": ["chart", "icon", "text block"],
  "use_cases": ["business presentation", "social media post"],
  "target_audience": "who would use this template",
  "keywords": ["keyword1", "keyword2"],
  "complexity": "simple | medium | complex",
  "format": "detected format or 'unknown'"
}"""


async def _embed(text: str, client: httpx.AsyncClient) -> list[float]:
    resp = await client.post(
        f"{OLLAMA_BASE_URL}/api/embeddings",
        json={"model": OLLAMA_EMBED_MODEL, "prompt": text},
        timeout=OLLAMA_TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()["embedding"]


async def _describe(image_path: Path, client: httpx.AsyncClient) -> dict:
    with open(image_path, "rb") as f:
        image_b64 = base64.b64encode(f.read()).decode()

    payload = {
        "model": OLLAMA_MODEL,
        "system": SYSTEM_PROMPT,
        "prompt": "Analyze this design template and return the JSON description.",
        "images": [image_b64],
        "stream": False,
        "options": {"temperature": 0.2},
    }

    resp = await client.post(
        f"{OLLAMA_BASE_URL}/api/generate",
        json=payload,
        timeout=OLLAMA_TIMEOUT,
    )
    resp.raise_for_status()
    raw = resp.json().get("response", "")
    return _parse_json(raw)


def _parse_json(raw: str) -> dict:
    match = re.search(r"```(?:json)?\s*([\s\S]+?)```", raw)
    if match:
        raw = match.group(1)
    try:
        data = json.loads(raw.strip())
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{[\s\S]+\}", raw)
    if match:
        try:
            data = json.loads(match.group(0))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    raise ValueError(f"Cannot parse JSON: {raw[:300]}")


def _desc_to_text(d: dict) -> str:
    parts = []
    for key in ("title", "description", "style", "use_cases", "keywords"):
        v = d.get(key)
        if v:
            parts.append(", ".join(v) if isinstance(v, list) else str(v))
    if d.get("colors"):
        parts.append("colors: " + ", ".join(d["colors"]))
    if d.get("elements"):
        parts.append("elements: " + ", ".join(d["elements"]))
    return " | ".join(parts)


# ─────────────────────────────────────────────────────────────────────────────
# Qdrant helpers
# ─────────────────────────────────────────────────────────────────────────────


async def _ensure_qdrant_collection(qc: AsyncQdrantClient) -> None:
    collections = await qc.get_collections()
    names = [c.name for c in collections.collections]
    if QDRANT_COLLECTION not in names:
        await qc.create_collection(
            collection_name=QDRANT_COLLECTION,
            vectors_config=VectorParams(size=QDRANT_VECTOR_SIZE, distance=Distance.COSINE),
        )
        logger.info(f"Qdrant: created collection '{QDRANT_COLLECTION}'")


async def _upsert_qdrant(
    qc: AsyncQdrantClient,
    template_id: str,
    ai_desc: dict,
    extra_payload: dict,
    http_client: httpx.AsyncClient,
) -> str:
    text = _desc_to_text(ai_desc)
    vector = await _embed(text, http_client)
    point_id = str(uuid.uuid4())
    await qc.upsert(
        collection_name=QDRANT_COLLECTION,
        points=[
            PointStruct(
                id=point_id,
                vector=vector,
                payload={
                    "template_id": template_id,
                    "ai_desc_json": ai_desc,
                    **extra_payload,
                },
            )
        ],
    )
    return point_id


# ─────────────────────────────────────────────────────────────────────────────
# Main worker loop
# ─────────────────────────────────────────────────────────────────────────────


async def run_worker(
    *,
    batch: int | None = None,
    source_filter: str | None = None,
    retry_failed: bool = False,
) -> None:
    global _current_template_id

    logger.info("Worker starting…")
    logger.info(f"  Ollama: {OLLAMA_BASE_URL}  model={OLLAMA_MODEL}")
    logger.info(f"  Qdrant: {QDRANT_HOST}:{QDRANT_PORT}")
    logger.info(f"  DB:     {DATABASE_URL[:50]}…")
    logger.info(f"  Storage:{STORAGE_PATH}")

    # ── DB connection ─────────────────────────────────────────────────────────
    conn = await asyncpg.connect(DATABASE_URL)
    qc = AsyncQdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)

    await _ensure_qdrant_collection(qc)

    statuses = ["pending", "failed"] if retry_failed else ["pending"]
    status_placeholders = ", ".join(f"${i+1}" for i in range(len(statuses)))

    source_clause = ""
    source_args: list = list(statuses)
    if source_filter:
        source_clause = f" AND source = ${len(source_args) + 1}"
        source_args.append(source_filter)

    FETCH_SQL = f"""
        SELECT id, title, preview_path, source, category, tags
        FROM   templates
        WHERE  ai_desc_status IN ({status_placeholders})
          AND  preview_path IS NOT NULL
          {source_clause}
        ORDER BY created_at
        LIMIT  1
        FOR UPDATE SKIP LOCKED
    """

    LOCK_SQL = """
        UPDATE templates
        SET    ai_desc_status = 'processing',
               updated_at     = NOW()
        WHERE  id = $1
    """

    SAVE_SQL = """
        UPDATE templates
        SET    ai_desc_status  = $2,
               ai_description  = $3,
               ai_processed_at = NOW(),
               ai_error        = $4,
               qdrant_id       = $5,
               updated_at      = NOW()
        WHERE  id = $1
    """

    RESET_SQL = """
        UPDATE templates
        SET    ai_desc_status = 'pending',
               updated_at     = NOW()
        WHERE  id = $1
    """

    processed = 0
    async with httpx.AsyncClient() as http_client:
        while not _stop.is_set():
            # ── Fetch next pending item ───────────────────────────────────────
            async with conn.transaction():
                row = await conn.fetchrow(FETCH_SQL, *source_args)
                if not row:
                    if batch is not None:
                        logger.info("No more pending items. Done.")
                        break
                    logger.info(f"Queue empty. Sleeping {SLEEP_WHEN_EMPTY}s…")
                    await asyncio.sleep(SLEEP_WHEN_EMPTY)
                    continue

                tid = str(row["id"])
                await conn.execute(LOCK_SQL, row["id"])

            _current_template_id = tid
            logger.info(f"Processing {tid}  title={row['title']!r}")

            try:
                # Resolve image path
                image_path = STORAGE_PATH / row["preview_path"]
                if not image_path.exists():
                    raise FileNotFoundError(f"Preview not found: {image_path}")

                # AI description
                ai_desc = await _describe(image_path, http_client)
                logger.success(f"  AI done: {ai_desc.get('title', '?')!r}")

                # Qdrant upsert
                qdrant_id = await _upsert_qdrant(
                    qc,
                    tid,
                    ai_desc,
                    {
                        "source": row["source"],
                        "title": row["title"] or "",
                        "category": row["category"] or "",
                        "tags": list(row["tags"] or []),
                    },
                    http_client,
                )
                logger.success(f"  Qdrant point: {qdrant_id}")

                # Save to DB
                await conn.execute(
                    SAVE_SQL,
                    row["id"],
                    "done",
                    json.dumps(ai_desc),
                    None,
                    uuid.UUID(qdrant_id),
                )
                processed += 1
                logger.info(f"  Saved. Total processed this session: {processed}")

            except Exception as e:
                logger.error(f"  Failed: {e}")
                await conn.execute(
                    SAVE_SQL,
                    row["id"],
                    "failed",
                    None,
                    str(e)[:2000],
                    None,
                )

            finally:
                _current_template_id = None

            if _stop.is_set():
                break

            if batch is not None and processed >= batch:
                logger.info(f"Batch of {batch} complete. Exiting.")
                break

            await asyncio.sleep(SLEEP_BETWEEN_ITEMS)

    # ── Graceful cleanup ──────────────────────────────────────────────────────
    if _current_template_id:
        logger.warning(f"Resetting in-progress item {_current_template_id} → pending")
        await conn.execute(RESET_SQL, uuid.UUID(_current_template_id))

    await conn.close()
    await qc.close()
    logger.info(f"Worker stopped. Processed {processed} items this session.")


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="AI Description Worker")
    p.add_argument(
        "--batch", type=int, default=None,
        help="Process N items then exit (default: run forever)",
    )
    p.add_argument(
        "--source", type=str, default=None,
        help="Only process templates from this source (my_designs | envato | freepik)",
    )
    p.add_argument(
        "--retry-failed", action="store_true",
        help="Also retry items with ai_desc_status = 'failed'",
    )
    p.add_argument(
        "--log-level", type=str, default="INFO",
        choices=["DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR"],
    )
    return p.parse_args()


if __name__ == "__main__":
    args = _parse_args()

    logger.remove()
    logger.add(sys.stderr, level=args.log_level,
               format="<green>{time:HH:mm:ss}</green> | <level>{level:<8}</level> | {message}")

    asyncio.run(
        run_worker(
            batch=args.batch,
            source_filter=args.source,
            retry_failed=args.retry_failed,
        )
    )
