"""File serving + temporary download link endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.api.schemas.storage import TempLinkCreate, TempLinkOut
from app.core import storage as store
from app.core.config import settings

router = APIRouter(tags=["storage"])


# ─────────────────────────────────────────────────────────────────────────────
# Static file serving (internal — for previews etc.)
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/files/{path:path}")
async def serve_file(path: str):
    """
    Serve any file from storage directly.
    e.g. GET /files/previews/abc.png
    """
    abs_path = settings.STORAGE_PATH / path
    if not abs_path.exists() or not abs_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    # Basic path traversal guard
    try:
        abs_path.resolve().relative_to(settings.STORAGE_PATH.resolve())
    except ValueError:
        raise HTTPException(status_code=403, detail="Forbidden")

    return FileResponse(str(abs_path))


# ─────────────────────────────────────────────────────────────────────────────
# Temporary download links
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/storage/links", response_model=TempLinkOut)
async def create_download_link(
    data: TempLinkCreate,
    db: AsyncSession = Depends(get_session),
):
    """Generate a temporary download link for a template's original file."""
    link = await store.create_temp_link(
        db=db,
        template_id=data.template_id,
        expire_hours=data.expire_hours,
        max_downloads=data.max_downloads,
    )
    return TempLinkOut(
        id=link.id,
        template_id=link.template_id,
        token=link.token,
        download_url=store.public_download_url(link.token),
        expires_at=link.expires_at,
        downloads_count=link.downloads_count,
        max_downloads=link.max_downloads,
        created_at=link.created_at,
    )


@router.get("/dl/{token}")
async def download_via_link(
    token: str,
    db: AsyncSession = Depends(get_session),
):
    """Resolve a temp link token and stream the file."""
    return await store.resolve_temp_link(db, token)
