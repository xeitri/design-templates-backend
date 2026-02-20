"""FastAPI application entry point."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from app.core.config import settings
from app.core import qdrant as qdrant_svc
from app.core.storage import _ensure_dirs

from app.api.routes import (
    converter,
    parser,
    search,
    storage,
    templates,
)


# ─────────────────────────────────────────────────────────────────────────────
# Lifespan
# ─────────────────────────────────────────────────────────────────────────────


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"Starting {settings.APP_NAME} v{settings.APP_VERSION}")

    # Ensure storage directories exist
    _ensure_dirs()

    # Ensure Qdrant collection exists
    try:
        await qdrant_svc.ensure_collection()
    except Exception as e:
        logger.warning(f"Qdrant not available at startup: {e}")

    yield

    logger.info("Shutdown complete")


# ─────────────────────────────────────────────────────────────────────────────
# App
# ─────────────────────────────────────────────────────────────────────────────


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "Backend for managing design templates. "
        "Modules: Converter · Parser (Envato/Freepik) · AI Description (Gemma 3 12B) · "
        "Vector Search (Qdrant) · Temp Download Links."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─────────────────────────────────────────────────────────────────────────────
# Routers
# ─────────────────────────────────────────────────────────────────────────────

app.include_router(templates.router)
app.include_router(parser.router)
app.include_router(search.router)
app.include_router(converter.router)
app.include_router(storage.router)


@app.get("/health", tags=["health"])
async def health():
    return {"status": "ok", "version": settings.APP_VERSION}
