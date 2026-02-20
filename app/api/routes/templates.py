"""CRUD + upload endpoints for templates."""

from __future__ import annotations

import math
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.api.schemas.template import TemplateCreate, TemplateListOut, TemplateOut, TemplateUpdate
from app.core import storage as store
from app.core.config import settings
from app.core.models import Template
from app.modules.converter.service import generate_previews

router = APIRouter(prefix="/templates", tags=["templates"])


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _enrich(t: Template) -> TemplateOut:
    out = TemplateOut.model_validate(t)
    if t.preview_path:
        out.preview_url = store.file_url(t.preview_path)
    if t.original_file_path:
        out.file_url = store.file_url(t.original_file_path)
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Routes
# ─────────────────────────────────────────────────────────────────────────────


@router.get("", response_model=TemplateListOut)
async def list_templates(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    source: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    ai_status: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_session),
):
    stmt = select(Template)
    if source:
        stmt = stmt.where(Template.source == source)
    if category:
        stmt = stmt.where(Template.category == category)
    if ai_status:
        stmt = stmt.where(Template.ai_desc_status == ai_status)

    total_stmt = select(func.count()).select_from(stmt.subquery())
    total = await db.scalar(total_stmt) or 0

    stmt = stmt.order_by(Template.created_at.desc())
    stmt = stmt.offset((page - 1) * per_page).limit(per_page)
    result = await db.execute(stmt)
    templates = result.scalars().all()

    return TemplateListOut(
        items=[_enrich(t) for t in templates],
        total=total,
        page=page,
        per_page=per_page,
        pages=math.ceil(total / per_page) if total else 0,
    )


@router.get("/{template_id}", response_model=TemplateOut)
async def get_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_session),
):
    t = await db.get(Template, template_id)
    if not t:
        raise HTTPException(status_code=404, detail="Template not found")
    return _enrich(t)


@router.post("", response_model=TemplateOut, status_code=status.HTTP_201_CREATED)
async def create_template(
    data: TemplateCreate,
    db: AsyncSession = Depends(get_session),
):
    template = Template(**data.model_dump())
    db.add(template)
    await db.flush()
    await db.refresh(template)
    return _enrich(template)


@router.patch("/{template_id}", response_model=TemplateOut)
async def update_template(
    template_id: uuid.UUID,
    data: TemplateUpdate,
    db: AsyncSession = Depends(get_session),
):
    t = await db.get(Template, template_id)
    if not t:
        raise HTTPException(status_code=404, detail="Template not found")

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(t, field, value)

    await db.flush()
    await db.refresh(t)
    return _enrich(t)


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_session),
):
    t = await db.get(Template, template_id)
    if not t:
        raise HTTPException(status_code=404, detail="Template not found")

    # Delete files from storage
    if t.original_file_path:
        store.delete_file(t.original_file_path)
    for p in (t.preview_paths or []):
        store.delete_file(p)

    await db.delete(t)


@router.post("/{template_id}/upload", response_model=TemplateOut)
async def upload_file(
    template_id: uuid.UUID,
    file: UploadFile = File(...),
    generate_preview: bool = Query(True),
    db: AsyncSession = Depends(get_session),
):
    """Upload an original file and optionally generate previews."""
    t = await db.get(Template, template_id)
    if not t:
        raise HTTPException(status_code=404, detail="Template not found")

    # Save uploaded file
    content = await file.read()
    ext = Path(file.filename or "file").suffix or ".bin"
    rel_path = await store.save_bytes(content, "originals", ext)

    t.original_file_path = rel_path
    t.original_file_size = len(content)
    t.original_file_type = ext.lstrip(".")

    if generate_preview:
        try:
            previews = await generate_previews(rel_path)
            t.preview_paths = previews
            t.preview_path = previews[0] if previews else None
        except Exception as e:
            logger.warning(f"Preview generation failed: {e}")

    await db.flush()
    await db.refresh(t)
    return _enrich(t)


@router.post("/{template_id}/generate-preview", response_model=TemplateOut)
async def regenerate_preview(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_session),
):
    """Re-run converter on the existing original file."""
    t = await db.get(Template, template_id)
    if not t:
        raise HTTPException(status_code=404, detail="Template not found")
    if not t.original_file_path:
        raise HTTPException(status_code=400, detail="No original file uploaded")

    previews = await generate_previews(t.original_file_path)
    t.preview_paths = previews
    t.preview_path = previews[0] if previews else None

    await db.flush()
    await db.refresh(t)
    return _enrich(t)
