"""
Freepik parser — uses the official Freepik API v1.

Docs: https://developers.freepik.com/

Set FREEPIK_API_KEY in .env (get from developers.freepik.com).
"""

from __future__ import annotations

from typing import Optional

from loguru import logger

from app.core.config import settings
from app.modules.parser.base import BaseParser, ParsedItem

FREEPIK_API = "https://api.freepik.com/v1"


class FreepikParser(BaseParser):
    source = "freepik"

    def _default_headers(self) -> dict:
        headers = super()._default_headers()
        if settings.FREEPIK_API_KEY:
            headers["x-freepik-api-key"] = settings.FREEPIK_API_KEY
        return headers

    # ── Public methods ────────────────────────────────────────────────────────

    async def search(
        self,
        query: str,
        page: int = 1,
        per_page: int = 20,
        resource_type: str = "vector",  # vector | photo | psd | icon
        filters: dict | None = None,
    ) -> list[ParsedItem]:
        """
        Search Freepik resources.

        resource_type options: vector, photo, psd, icon, video, template
        """
        params: dict = {
            "term": query,
            "page": page,
            "limit": per_page,
        }
        if resource_type:
            params["filters[content_type][graphic]"] = resource_type
        if filters:
            params.update(filters)

        logger.info(f"Freepik: search '{query}' type={resource_type} page={page}")

        try:
            resp = await self._get_with_retry(
                f"{FREEPIK_API}/resources", params=params
            )
            data = resp.json()
        except Exception as e:
            logger.error(f"Freepik search failed: {e}")
            return []

        resources = data.get("data", [])
        return [self._map_resource(r) for r in resources]

    async def get_item(self, item_id: str) -> Optional[ParsedItem]:
        """Fetch single resource details."""
        try:
            resp = await self._get_with_retry(f"{FREEPIK_API}/resources/{item_id}")
            data = resp.json().get("data", {})
            return self._map_resource(data)
        except Exception as e:
            logger.error(f"Freepik get_item {item_id} failed: {e}")
            return None

    # ── Mapping ───────────────────────────────────────────────────────────────

    def _map_resource(self, r: dict) -> ParsedItem:
        # Tags
        tags = [t.get("name", "") for t in r.get("tags", []) if t.get("name")]

        # Previews
        image_data = r.get("image", {})
        previews = []
        if image_data.get("source", {}).get("url"):
            previews.append(image_data["source"]["url"])
        for thumb in image_data.get("thumbs", []):
            if thumb.get("url"):
                previews.append(thumb["url"])

        # Category
        category = None
        for cat in r.get("categories", []):
            category = cat.get("slug") or cat.get("name")
            break

        return ParsedItem(
            source=self.source,
            external_id=str(r.get("id", "")),
            title=r.get("title", "Untitled"),
            description=r.get("description", ""),
            category=category,
            tags=tags,
            author=r.get("author", {}).get("name", ""),
            license_type=r.get("license", ""),
            source_url=r.get("url", ""),
            preview_urls=previews,
            file_type=r.get("type", ""),
            source_metadata={
                "is_premium": r.get("is_premium", False),
                "downloads": r.get("stats", {}).get("downloads"),
                "likes": r.get("stats", {}).get("likes"),
                "freepik_id": r.get("id"),
            },
        )
