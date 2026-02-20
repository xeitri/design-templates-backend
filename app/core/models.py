import uuid
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

UTC = timezone.utc


def utcnow() -> datetime:
    return datetime.now(UTC)


# ─────────────────────────────────────────────────────────────────────────────
# Templates
# ─────────────────────────────────────────────────────────────────────────────


class Template(Base):
    """
    Central table for ALL design templates regardless of source.

    source values:
      my_designs  — manually uploaded originals
      envato      — scraped from Envato (ThemeForest / GraphicRiver)
      freepik     — scraped from Freepik
      telegram    — parsed from Telegram channels (future)
    """

    __tablename__ = "templates"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="my_designs")
    external_id: Mapped[Optional[str]] = mapped_column(String(500), index=True)

    # ── Basic info ────────────────────────────────────────────────────────────
    title: Mapped[Optional[str]] = mapped_column(String(1000))
    description: Mapped[Optional[str]] = mapped_column(Text)
    category: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    subcategory: Mapped[Optional[str]] = mapped_column(String(255))
    tags: Mapped[Optional[List[str]]] = mapped_column(ARRAY(String), default=list)
    author: Mapped[Optional[str]] = mapped_column(String(500))
    license_type: Mapped[Optional[str]] = mapped_column(String(255))

    # ── Original file ─────────────────────────────────────────────────────────
    original_file_path: Mapped[Optional[str]] = mapped_column(Text)
    original_file_size: Mapped[Optional[int]] = mapped_column(BigInteger)
    original_file_type: Mapped[Optional[str]] = mapped_column(String(100))  # psd, ai, pdf…

    # ── Previews ──────────────────────────────────────────────────────────────
    preview_path: Mapped[Optional[str]] = mapped_column(Text)           # main preview
    preview_paths: Mapped[Optional[List[str]]] = mapped_column(ARRAY(String), default=list)

    # ── AI Description ────────────────────────────────────────────────────────
    ai_desc_status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="pending", index=True
    )
    # pending → processing → done | failed
    ai_description: Mapped[Optional[dict]] = mapped_column(JSONB)
    ai_processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    ai_error: Mapped[Optional[str]] = mapped_column(Text)

    # ── Qdrant ────────────────────────────────────────────────────────────────
    qdrant_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True))

    # ── Source metadata ───────────────────────────────────────────────────────
    source_url: Mapped[Optional[str]] = mapped_column(Text)
    source_metadata: Mapped[Optional[dict]] = mapped_column(JSONB, default=dict)

    # ── Stats ─────────────────────────────────────────────────────────────────
    downloads_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    # ── Relationships ─────────────────────────────────────────────────────────
    temp_links: Mapped[List["TempLink"]] = relationship(
        "TempLink", back_populates="template", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Template id={self.id} source={self.source} title={self.title!r}>"


# ─────────────────────────────────────────────────────────────────────────────
# Temporary Download Links
# ─────────────────────────────────────────────────────────────────────────────


class TempLink(Base):
    """Time-limited, optionally download-count-limited download tokens."""

    __tablename__ = "temp_links"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    template_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("templates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token: Mapped[str] = mapped_column(String(500), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    downloads_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_downloads: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    template: Mapped["Template"] = relationship("Template", back_populates="temp_links")


# ─────────────────────────────────────────────────────────────────────────────
# Parser Sessions
# ─────────────────────────────────────────────────────────────────────────────


class ParserSession(Base):
    """Tracks a single parser run (source + query params + progress)."""

    __tablename__ = "parser_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    source: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="running", index=True
    )
    # running | completed | failed | cancelled
    query_params: Mapped[Optional[dict]] = mapped_column(JSONB, default=dict)
    found_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    saved_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    error: Mapped[Optional[str]] = mapped_column(Text)
    metadata: Mapped[Optional[dict]] = mapped_column(JSONB, default=dict)
