"""Base parser class shared by Envato and Freepik parsers."""

from __future__ import annotations

import asyncio
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import aiofiles
import httpx
from loguru import logger

from app.core.config import settings
from app.core import storage as store


@dataclass
class ParsedItem:
    """Normalized representation of a found template."""

    source: str
    external_id: str
    title: str
    source_url: str

    description: Optional[str] = None
    category: Optional[str] = None
    subcategory: Optional[str] = None
    tags: list[str] = field(default_factory=list)
    author: Optional[str] = None
    license_type: Optional[str] = None

    # Remote URLs to download
    download_url: Optional[str] = None
    preview_urls: list[str] = field(default_factory=list)

    file_type: Optional[str] = None      # psd, ai, pdf…
    file_size: Optional[int] = None

    source_metadata: dict = field(default_factory=dict)


class BaseParser(ABC):
    """Abstract base for all parsers."""

    source: str = "unknown"

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "BaseParser":
        self._client = httpx.AsyncClient(
            timeout=settings.PARSER_TIMEOUT,
            follow_redirects=True,
            headers=self._default_headers(),
        )
        return self

    async def __aexit__(self, *_) -> None:
        if self._client:
            await self._client.aclose()

    def _default_headers(self) -> dict:
        return {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        }

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("Parser not used as async context manager")
        return self._client

    # ── Abstract ──────────────────────────────────────────────────────────────

    @abstractmethod
    async def search(self, query: str, page: int = 1, per_page: int = 20) -> list[ParsedItem]:
        """Search and return a page of results."""
        ...

    @abstractmethod
    async def get_item(self, item_id: str) -> Optional[ParsedItem]:
        """Fetch a single item by its external ID."""
        ...

    # ── Helpers ───────────────────────────────────────────────────────────────

    async def _get_with_retry(self, url: str, **kwargs) -> httpx.Response:
        for attempt in range(settings.PARSER_MAX_RETRIES):
            try:
                resp = await self.client.get(url, **kwargs)
                resp.raise_for_status()
                await asyncio.sleep(settings.PARSER_REQUEST_DELAY)
                return resp
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 429:
                    wait = 2 ** (attempt + 1)
                    logger.warning(f"Parser: rate-limited, waiting {wait}s")
                    await asyncio.sleep(wait)
                elif attempt == settings.PARSER_MAX_RETRIES - 1:
                    raise
            except httpx.RequestError as e:
                if attempt == settings.PARSER_MAX_RETRIES - 1:
                    raise
                logger.warning(f"Parser: request error ({e}), retry {attempt + 1}")
                await asyncio.sleep(1)
        raise RuntimeError("Max retries exceeded")

    async def download_file(self, url: str) -> tuple[str, str]:
        """
        Download file from url → saves to storage/originals/.
        Returns (relative_path, detected_extension).
        """
        logger.info(f"Parser: downloading {url[:80]}…")
        resp = await self.client.get(url)
        resp.raise_for_status()

        # Guess extension from content-type or URL
        content_type = resp.headers.get("content-type", "")
        ext = _ext_from_content_type(content_type) or Path(url.split("?")[0]).suffix or ".bin"

        rel_path = await store.save_bytes(resp.content, "originals", ext)
        logger.info(f"Parser: saved → {rel_path} ({len(resp.content)} bytes)")
        return rel_path, ext.lstrip(".")

    async def download_preview(self, url: str) -> Optional[str]:
        """Download a preview image; returns relative path or None on failure."""
        try:
            resp = await self.client.get(url)
            resp.raise_for_status()
            ext = ".jpg"
            ct = resp.headers.get("content-type", "")
            if "png" in ct:
                ext = ".png"
            elif "webp" in ct:
                ext = ".webp"
            return await store.save_bytes(resp.content, "previews", ext)
        except Exception as e:
            logger.warning(f"Parser: preview download failed ({url}): {e}")
            return None


def _ext_from_content_type(ct: str) -> str:
    mapping = {
        "application/zip": ".zip",
        "application/x-zip-compressed": ".zip",
        "application/pdf": ".pdf",
        "application/octet-stream": ".bin",
        "image/png": ".png",
        "image/jpeg": ".jpg",
        "image/webp": ".webp",
    }
    for key, ext in mapping.items():
        if key in ct.lower():
            return ext
    return ""
