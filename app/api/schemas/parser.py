from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class ParserSearchRequest(BaseModel):
    source: str          # envato | freepik
    query: str
    pages: int = 1
    per_page: int = 20
    extra_params: dict = {}


class ParserSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str
    status: str
    query_params: Optional[dict] = None
    found_count: int
    saved_count: int
    failed_count: int
    started_at: datetime
    finished_at: Optional[datetime] = None
    error: Optional[str] = None
