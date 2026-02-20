"""
Envato parser — uses the official Envato Market API.

Docs: https://build.envato.com/api/

Set ENVATO_API_TOKEN in .env (get from build.envato.com → My Apps → New Token).
Scopes required: View and Search Envato sites.
"""

from __future__ import annotations

from typing import Optional

from loguru import logger

from app.core.config import settings
from app.modules.parser.base import BaseParser, ParsedItem

ENVATO_API = "https://api.envato.com/v1"
ENVATO_SEARCH_API = "https://api.envato.com/v1/discovery/search/search/item"


class EnvatoParser(BaseParser):
    source = "envato"

    def _default_headers(self) -> dict:
        headers = super()._default_headers()
        if settings.ENVATO_API_TOKEN:
            headers["Authorization"] = f"Bearer {settings.ENVATO_API_TOKEN}"
        return headers

    # ── Public methods ────────────────────────────────────────────────────────

    async def search(
        self,
        query: str,
        page: int = 1,
        per_page: int = 20,
        site: str = "graphicriver.net",
        category: str | None = None,
    ) -> list[ParsedItem]:
        """
        Search Envato Market.

        site options: themeforest.net, codecanyon.net, graphicriver.net,
                      videohive.net, photodune.net, 3docean.net
        """
        params: dict = {
            "term": query,
            "site": site,
            "page": page,
            "page_size": per_page,
            "sort_by": "relevance",
        }
        if category:
            params["category"] = category

        logger.info(f"Envato: search '{query}' site={site} page={page}")

        try:
            resp = await self._get_with_retry(ENVATO_SEARCH_API, params=params)
            data = resp.json()
        except Exception as e:
            logger.error(f"Envato search failed: {e}")
            return []

        items = data.get("matches", [])
        return [self._map_item(item) for item in items]

    async def get_item(self, item_id: str) -> Optional[ParsedItem]:
        """Fetch single item details."""
        try:
            resp = await self._get_with_retry(
                f"{ENVATO_API}/market/catalog/item",
                params={"id": item_id},
            )
            data = resp.json()
            return self._map_item(data)
        except Exception as e:
            logger.error(f"Envato get_item {item_id} failed: {e}")
            return None

    # ── Mapping ───────────────────────────────────────────────────────────────

    def _map_item(self, item: dict) -> ParsedItem:
        tags_raw = item.get("tags", "") or ""
        tags = [t.strip() for t in tags_raw.split(",") if t.strip()]

        previews = []
        if item.get("previews"):
            prev = item["previews"]
            if prev.get("landscape_preview"):
                previews.append(prev["landscape_preview"].get("landscape_url", ""))
            if prev.get("icon_with_landscape_preview"):
                previews.append(
                    prev["icon_with_landscape_preview"].get("landscape_url", "")
                )
        previews = [p for p in previews if p]

        return ParsedItem(
            source=self.source,
            external_id=str(item.get("id", "")),
            title=item.get("name", "Untitled"),
            description=item.get("description", ""),
            category=item.get("category", ""),
            subcategory=item.get("attributes", {}).get("subcategory", ""),
            tags=tags,
            author=item.get("author_username", ""),
            license_type="regular",
            source_url=item.get("url", ""),
            preview_urls=previews,
            file_type=item.get("attributes", {}).get("file_types", [""])[0]
            if item.get("attributes", {}).get("file_types")
            else None,
            source_metadata={
                "price": item.get("price_cents"),
                "rating": item.get("rating"),
                "sales": item.get("number_of_sales"),
                "site": item.get("site", ""),
            },
        )
