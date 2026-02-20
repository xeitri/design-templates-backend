from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class TempLinkCreate(BaseModel):
    template_id: uuid.UUID
    expire_hours: int = 24
    max_downloads: Optional[int] = None


class TempLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    template_id: uuid.UUID
    token: str
    download_url: str
    expires_at: datetime
    downloads_count: int
    max_downloads: Optional[int] = None
    created_at: datetime
