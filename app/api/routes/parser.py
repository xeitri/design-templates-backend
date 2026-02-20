"""Parser control endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.api.schemas.parser import ParserSearchRequest, ParserSessionOut
from app.core.models import ParserSession
from app.modules.parser.service import run_search

router = APIRouter(prefix="/parser", tags=["parser"])


@router.post("/search", response_model=ParserSessionOut, status_code=202)
async def start_search(
    req: ParserSearchRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_session),
):
    """
    Start a background parser job.
    Returns a session object immediately; check /parser/sessions/{id} for progress.
    """
    if req.source not in ("envato", "freepik"):
        raise HTTPException(400, detail="source must be 'envato' or 'freepik'")

    # Create session row immediately so client can track it
    session = ParserSession(
        source=req.source,
        status="running",
        query_params={"query": req.query, **req.extra_params},
    )
    db.add(session)
    await db.flush()
    await db.refresh(session)

    # Run in background
    background_tasks.add_task(
        run_search,
        db,
        req.source,
        req.query,
        req.pages,
        req.per_page,
        req.extra_params,
    )

    return ParserSessionOut.model_validate(session)


@router.get("/sessions", response_model=list[ParserSessionOut])
async def list_sessions(
    source: str | None = None,
    status: str | None = None,
    limit: int = 20,
    db: AsyncSession = Depends(get_session),
):
    stmt = select(ParserSession).order_by(ParserSession.started_at.desc()).limit(limit)
    if source:
        stmt = stmt.where(ParserSession.source == source)
    if status:
        stmt = stmt.where(ParserSession.status == status)

    result = await db.execute(stmt)
    return [ParserSessionOut.model_validate(s) for s in result.scalars()]


@router.get("/sessions/{session_id}", response_model=ParserSessionOut)
async def get_session_status(
    session_id: uuid.UUID,
    db: AsyncSession = Depends(get_session),
):
    s = await db.get(ParserSession, session_id)
    if not s:
        raise HTTPException(404, detail="Session not found")
    return ParserSessionOut.model_validate(s)
