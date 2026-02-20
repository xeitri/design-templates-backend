"""Converter endpoints — upload a file, get back preview paths."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import BaseModel

from app.core import storage as store
from app.modules.converter.service import generate_previews

router = APIRouter(prefix="/converter", tags=["converter"])


class ConvertResponse(BaseModel):
    preview_paths: list[str]
    preview_urls: list[str]
    main_preview_url: str | None


@router.post("/preview", response_model=ConvertResponse)
async def convert_to_preview(
    file: UploadFile = File(...),
    keep_original: bool = Query(False, description="Save original to storage too"),
):
    """
    Upload any design file → get back PNG preview URL(s).
    Does NOT save anything to the DB.
    """
    ext = Path(file.filename or "upload").suffix or ".bin"
    content = await file.read()

    # Save to temp area first
    tmp_path = await store.save_bytes(content, "temp", ext)
    try:
        preview_paths = await generate_previews(tmp_path)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(400, detail=str(e))
    except Exception as e:
        raise HTTPException(500, detail=f"Conversion failed: {e}")
    finally:
        if not keep_original:
            store.delete_file(tmp_path)

    urls = [store.file_url(p) for p in preview_paths]
    return ConvertResponse(
        preview_paths=preview_paths,
        preview_urls=urls,
        main_preview_url=urls[0] if urls else None,
    )
