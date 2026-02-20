from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # ── App ──────────────────────────────────────────────────────────────────
    APP_NAME: str = "Design Templates Backend"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    BASE_URL: str = "http://localhost:8000"

    # ── PostgreSQL ────────────────────────────────────────────────────────────
    DATABASE_URL: str = (
        "postgresql+asyncpg://dtb_user:dtb_password@localhost:5432/design_templates"
    )

    # ── Qdrant ────────────────────────────────────────────────────────────────
    QDRANT_HOST: str = "localhost"
    QDRANT_PORT: int = 6333
    QDRANT_COLLECTION_TEMPLATES: str = "templates"
    QDRANT_VECTOR_SIZE: int = 768  # nomic-embed-text dimension

    # ── Ollama ────────────────────────────────────────────────────────────────
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "gemma3:12b"
    OLLAMA_EMBED_MODEL: str = "nomic-embed-text"
    OLLAMA_TIMEOUT: int = 180

    # ── Redis ─────────────────────────────────────────────────────────────────
    REDIS_URL: str = "redis://localhost:6379/0"

    # ── Storage ───────────────────────────────────────────────────────────────
    STORAGE_PATH: Path = Path("./storage")

    @property
    def originals_dir(self) -> Path:
        return self.STORAGE_PATH / "originals"

    @property
    def previews_dir(self) -> Path:
        return self.STORAGE_PATH / "previews"

    @property
    def temp_dir(self) -> Path:
        return self.STORAGE_PATH / "temp"

    # ── Temp Links ────────────────────────────────────────────────────────────
    TEMP_LINK_EXPIRE_HOURS: int = 24
    TEMP_LINK_MAX_DOWNLOADS: Optional[int] = None
    TEMP_LINK_SECRET: str = "change_me_secret"

    # ── Parser ────────────────────────────────────────────────────────────────
    PARSER_REQUEST_DELAY: float = 1.5
    PARSER_MAX_RETRIES: int = 3
    PARSER_TIMEOUT: int = 30

    # ── Envato ────────────────────────────────────────────────────────────────
    ENVATO_API_TOKEN: Optional[str] = None

    # ── Freepik ───────────────────────────────────────────────────────────────
    FREEPIK_API_KEY: Optional[str] = None

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
