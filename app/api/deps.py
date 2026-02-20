from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db

# Re-export for use in routes
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async for session in get_db():
        yield session
