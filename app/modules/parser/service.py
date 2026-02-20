"""
Parser orchestration service.

Flow per item:
  1. Parser finds item metadata (ParsedItem)
  2. Download preview images
  3. Run Converter → generate previews (if none downloaded)
  4. Send main preview to AI Description service → get JSON
  5. Embed JSON description → upsert into Qdrant
  6. Save Template row to PostgreSQL
  7. Update ParserSession counters
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import qdrant as qdrant_svc
from app.core.models import ParserSession, Template
from app.modules.ai_description.service import describe_image
from app.modules.converter.service import generate_previews
from app.modules.parser.base import BaseParser, ParsedItem
from app.modules.parser.envato import EnvatoParser
from app.modules.parser.freepik import FreepikParser

UTC = timezone.utc


# ─────────────────────────────────────────────────────────────────────────────
# Public entry points
# ─────────────────────────────────────────────────────────────────────────────


def get_parser(source: str) -> BaseParser:
    if source == "envato":
        return EnvatoParser()
    elif source == "freepik":
        return FreepikParser()
    raise ValueError(f"Unknown source: {source}")


async def run_search(
    db: AsyncSession,
    source: str,
    query: str,
    pages: int = 1,
    per_page: int = 20,
    extra_params: dict | None = None,
) -> uuid.UUID:
    """
    Start a parser session for the given source + query.
    Runs synchronously (caller should run in background task in production).
    Returns the ParserSession id.
    """
    session = ParserSession(source=source, query_params={"query": query, **(extra_params or {})})
    db.add(session)
    await db.flush()
    session_id = session.id
    logger.info(f"Parser session {session_id}: source={source} query='{query}'")

    try:
        async with get_parser(source) as parser:
            for page in range(1, pages + 1):
                items = await parser.search(query, page=page, per_page=per_page)
                session.found_count += len(items)

                for item in items:
                    try:
                        template_id = await _process_item(db, parser, item, session_id)
                        if template_id:
                            session.saved_count += 1
                    except Exception as e:
                        session.failed_count += 1
                        logger.error(f"Parser: item {item.external_id} failed: {e}")

                await db.flush()

        session.status = "completed"
    except Exception as e:
        session.status = "failed"
        session.error = str(e)
        logger.error(f"Parser session {session_id} failed: {e}")
    finally:
        session.finished_at = datetime.now(UTC)
        await db.flush()

    return session_id


# ─────────────────────────────────────────────────────────────────────────────
# Per-item processing
# ─────────────────────────────────────────────────────────────────────────────


async def _process_item(
    db: AsyncSession,
    parser: BaseParser,
    item: ParsedItem,
    session_id: uuid.UUID,
) -> Optional[uuid.UUID]:
    # Skip duplicates
    existing = await db.scalar(
        select(Template.id).where(
            Template.source == item.source,
            Template.external_id == item.external_id,
        )
    )
    if existing:
        logger.debug(f"Parser: skip duplicate {item.source}/{item.external_id}")
        return None

    # Download previews
    preview_paths: list[str] = []
    for url in item.preview_urls[:3]:
        p = await parser.download_preview(url)
        if p:
            preview_paths.append(p)

    main_preview = preview_paths[0] if preview_paths else None

    # AI description (if we have a preview image)
    ai_description: Optional[dict] = None
    ai_status = "pending"
    qdrant_id: Optional[str] = None

    if main_preview:
        try:
            ai_description = await describe_image(main_preview)
            ai_status = "done"

            # Index in Qdrant
            qdrant_id = await qdrant_svc.upsert_template(
                template_id=uuid.uuid4(),  # will be updated after insert
                ai_description=ai_description,
                payload={
                    "source": item.source,
                    "title": item.title,
                    "category": item.category or "",
                    "tags": item.tags,
                },
            )
        except Exception as e:
            ai_status = "failed"
            logger.warning(f"Parser: AI description failed for {item.external_id}: {e}")

    # Save to DB
    template = Template(
        source=item.source,
        external_id=item.external_id,
        title=item.title,
        description=item.description,
        category=item.category,
        subcategory=item.subcategory,
        tags=item.tags or [],
        author=item.author,
        license_type=item.license_type,
        original_file_type=item.file_type,
        original_file_size=item.file_size,
        preview_path=main_preview,
        preview_paths=preview_paths,
        ai_desc_status=ai_status,
        ai_description=ai_description,
        ai_processed_at=datetime.now(UTC) if ai_description else None,
        qdrant_id=uuid.UUID(qdrant_id) if qdrant_id else None,
        source_url=item.source_url,
        source_metadata={**item.source_metadata, "parser_session_id": str(session_id)},
    )
    db.add(template)
    await db.flush()
    await db.refresh(template)

    # Update Qdrant point with real template_id
    if qdrant_id and ai_description:
        await qdrant_svc.upsert_template(
            template_id=template.id,
            ai_description=ai_description,
            payload={
                "source": item.source,
                "title": item.title,
                "category": item.category or "",
                "tags": item.tags,
            },
        )

    logger.info(f"Parser: saved {item.source}/{item.external_id} → {template.id}")
    return template.id
