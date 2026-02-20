"""
Local file storage + temporary download links.

Directory layout (STORAGE_PATH/):
  originals/  — original uploaded / downloaded files
  previews/   — generated preview images
  temp/       — scratch space for converter

Temp link flow:
  1. POST /storage/links  → creates TempLink row, returns /dl/{token}
  2. GET  /dl/{token}     → validates token, increments counter, streams file
"""

from __future__ import annotations

import secrets
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiofiles
from fastapi import HTTPException
from fastapi.responses import FileResponse
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.models import TempLink, Template

UTC = timezone.utc


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────


def _abs(relative_path: str) -> Path:
    return settings.STORAGE_PATH / relative_path


def _ensure_dirs() -> None:
    for d in (settings.originals_dir, settings.previews_dir, settings.temp_dir):
        d.mkdir(parents=True, exist_ok=True)


# ─────────────────────────────────────────────────────────────────────────────
# File operations
# ─────────────────────────────────────────────────────────────────────────────


def save_file_sync(src: Path, subfolder: str, filename: str | None = None) -> str:
    """
    Move/copy src into storage/<subfolder>/<uuid>.<ext>.
    Returns relative path (e.g. 'originals/abc123.psd').
    """
    _ensure_dirs()
    ext = src.suffix
    dest_name = filename or f"{uuid.uuid4()}{ext}"
    dest = settings.STORAGE_PATH / subfolder / dest_name
    shutil.copy2(src, dest)
    rel = f"{subfolder}/{dest_name}"
    logger.debug(f"Storage: saved {rel}")
    return rel


async def save_bytes(data: bytes, subfolder: str, extension: str) -> str:
    """Save raw bytes; returns relative path."""
    _ensure_dirs()
    dest_name = f"{uuid.uuid4()}{extension}"
    dest = settings.STORAGE_PATH / subfolder / dest_name
    async with aiofiles.open(dest, "wb") as f:
        await f.write(data)
    return f"{subfolder}/{dest_name}"


def delete_file(relative_path: str) -> None:
    p = _abs(relative_path)
    if p.exists():
        p.unlink()
        logger.debug(f"Storage: deleted {relative_path}")


def file_url(relative_path: str) -> str:
    """Public URL to stream a stored file (via /files/ route)."""
    return f"{settings.BASE_URL}/files/{relative_path}"


# ─────────────────────────────────────────────────────────────────────────────
# Temporary download links
# ─────────────────────────────────────────────────────────────────────────────


async def create_temp_link(
    db: AsyncSession,
    template_id: uuid.UUID,
    expire_hours: int | None = None,
    max_downloads: int | None = None,
) -> TempLink:
    expire_hours = expire_hours or settings.TEMP_LINK_EXPIRE_HOURS
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(UTC) + timedelta(hours=expire_hours)

    link = TempLink(
        template_id=template_id,
        token=token,
        expires_at=expires_at,
        max_downloads=max_downloads or settings.TEMP_LINK_MAX_DOWNLOADS,
    )
    db.add(link)
    await db.flush()
    await db.refresh(link)
    logger.info(f"TempLink created: token={token} template={template_id}")
    return link


async def resolve_temp_link(db: AsyncSession, token: str) -> FileResponse:
    """Validate token → return FileResponse or raise HTTP 4xx."""
    now = datetime.now(UTC)

    result = await db.execute(
        select(TempLink).where(TempLink.token == token)
    )
    link = result.scalar_one_or_none()

    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    if link.expires_at < now:
        raise HTTPException(status_code=410, detail="Link expired")
    if link.max_downloads and link.downloads_count >= link.max_downloads:
        raise HTTPException(status_code=410, detail="Download limit reached")

    # Load template
    tpl = await db.get(Template, link.template_id)
    if not tpl or not tpl.original_file_path:
        raise HTTPException(status_code=404, detail="File not found")

    file_path = _abs(tpl.original_file_path)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File missing from storage")

    # Increment counter
    link.downloads_count += 1
    tpl.downloads_count += 1
    await db.flush()

    filename = file_path.name
    return FileResponse(
        path=str(file_path),
        filename=filename,
        media_type="application/octet-stream",
    )


def public_download_url(token: str) -> str:
    return f"{settings.BASE_URL}/dl/{token}"
