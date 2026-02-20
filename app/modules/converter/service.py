"""
Converter module — turns any design file into PNG preview(s).

Supported inputs:
  pdf, psd, psb, ai, eps, svg, png, jpg, jpeg, gif, webp, zip (first image inside)

Returns a list of PNG file paths (relative to storage/).
"""

from __future__ import annotations

import io
import shutil
import zipfile
from pathlib import Path

from loguru import logger
from PIL import Image

from app.core.config import settings
from app.core import storage as store

MAX_PREVIEW_SIZE = (1920, 1920)
PREVIEW_QUALITY = 92


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────


async def generate_previews(file_path: str) -> list[str]:
    """
    Accept a relative storage path, return a list of relative preview paths.
    The first element is the "main" preview.
    """
    abs_path = settings.STORAGE_PATH / file_path
    if not abs_path.exists():
        raise FileNotFoundError(f"File not found: {abs_path}")

    ext = abs_path.suffix.lower().lstrip(".")
    logger.info(f"Converter: processing {abs_path.name} (ext={ext})")

    if ext in ("png", "jpg", "jpeg", "gif", "webp"):
        return [await _convert_image(abs_path)]
    elif ext == "pdf":
        return await _convert_pdf(abs_path)
    elif ext in ("psd", "psb"):
        return [await _convert_psd(abs_path)]
    elif ext in ("ai", "eps"):
        return [await _convert_eps(abs_path)]
    elif ext == "svg":
        return [await _convert_svg(abs_path)]
    elif ext == "zip":
        return await _convert_zip(abs_path)
    else:
        raise ValueError(f"Unsupported file type: .{ext}")


# ─────────────────────────────────────────────────────────────────────────────
# Converters
# ─────────────────────────────────────────────────────────────────────────────


async def _convert_image(path: Path) -> str:
    img = Image.open(path).convert("RGB")
    img.thumbnail(MAX_PREVIEW_SIZE, Image.LANCZOS)
    return await _save_preview(img)


async def _convert_pdf(path: Path) -> list[str]:
    try:
        from pdf2image import convert_from_path

        pages = convert_from_path(str(path), dpi=150, first_page=1, last_page=3)
        previews = []
        for page in pages:
            page.thumbnail(MAX_PREVIEW_SIZE, Image.LANCZOS)
            previews.append(await _save_preview(page))
        return previews if previews else [await _placeholder()]
    except Exception as e:
        logger.warning(f"pdf2image failed ({e}), falling back to ImageMagick")
        return [await _convert_via_imagemagick(path)]


async def _convert_psd(path: Path) -> str:
    try:
        from psd_tools import PSDImage

        psd = PSDImage.open(str(path))
        img = psd.composite()
        img = img.convert("RGB")
        img.thumbnail(MAX_PREVIEW_SIZE, Image.LANCZOS)
        return await _save_preview(img)
    except Exception as e:
        logger.warning(f"psd-tools failed ({e}), using ImageMagick")
        return await _convert_via_imagemagick(path)


async def _convert_eps(path: Path) -> str:
    return await _convert_via_imagemagick(path)


async def _convert_svg(path: Path) -> str:
    try:
        import cairosvg

        png_data = cairosvg.svg2png(
            url=str(path), output_width=1920, output_height=1920
        )
        return await store.save_bytes(png_data, "previews", ".png")
    except Exception as e:
        logger.warning(f"cairosvg failed ({e}), using ImageMagick")
        return await _convert_via_imagemagick(path)


async def _convert_zip(path: Path) -> list[str]:
    """Extract and convert up to 3 image files from a zip archive."""
    IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
    previews: list[str] = []

    with zipfile.ZipFile(path, "r") as zf:
        image_names = [
            n for n in zf.namelist() if Path(n).suffix.lower() in IMAGE_EXTS
        ][:3]

        for name in image_names:
            data = zf.read(name)
            img = Image.open(io.BytesIO(data)).convert("RGB")
            img.thumbnail(MAX_PREVIEW_SIZE, Image.LANCZOS)
            previews.append(await _save_preview(img))

    return previews if previews else [await _placeholder()]


async def _convert_via_imagemagick(path: Path) -> str:
    import asyncio

    out_path = settings.temp_dir / f"{path.stem}_preview.png"
    proc = await asyncio.create_subprocess_exec(
        "convert",
        f"{path}[0]",          # first frame/page only
        "-flatten",
        "-resize", "1920x1920>",
        str(out_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ImageMagick error: {stderr.decode()}")

    rel = store.save_file_sync(out_path, "previews")
    out_path.unlink(missing_ok=True)
    return rel


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


async def _save_preview(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return await store.save_bytes(buf.getvalue(), "previews", ".png")


async def _placeholder() -> str:
    img = Image.new("RGB", (800, 600), color=(220, 220, 220))
    return await _save_preview(img)
