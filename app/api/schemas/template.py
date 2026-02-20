from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class TemplateBase(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    subcategory: Optional[str] = None
    tags: list[str] = []
    author: Optional[str] = None
    license_type: Optional[str] = None


class TemplateCreate(TemplateBase):
    source: str = "my_designs"
    external_id: Optional[str] = None
    source_url: Optional[str] = None


class TemplateUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    subcategory: Optional[str] = None
    tags: Optional[list[str]] = None
    author: Optional[str] = None
    license_type: Optional[str] = None


class TemplateOut(TemplateBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str
    external_id: Optional[str] = None
    original_file_path: Optional[str] = None
    original_file_size: Optional[int] = None
    original_file_type: Optional[str] = None
    preview_path: Optional[str] = None
    preview_paths: list[str] = []
    ai_desc_status: str
    ai_description: Optional[dict] = None
    ai_processed_at: Optional[datetime] = None
    qdrant_id: Optional[uuid.UUID] = None
    source_url: Optional[str] = None
    downloads_count: int
    created_at: datetime
    updated_at: datetime

    # Computed URL fields
    preview_url: Optional[str] = None
    file_url: Optional[str] = None


class TemplateListOut(BaseModel):
    items: list[TemplateOut]
    total: int
    page: int
    per_page: int
    pages: int
