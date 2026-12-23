"""Async SQLAlchemy engine, session factory, and declarative base."""
import ssl
from collections.abc import AsyncGenerator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Base class for all Satyzen AI ORM models."""


def _build_async_engine_config(raw_url: str) -> tuple[str, dict]:
    """Normalize PostgreSQL URLs (including Neon/Supabase sslmode params) for asyncpg."""
    url = raw_url.strip()
    if url.startswith("postgresql+psycopg://"):
        url = url.replace("postgresql+psycopg://", "postgresql+asyncpg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    elif url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+asyncpg://", 1)

    parts = urlsplit(url)
    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    connect_args: dict = {}
    filtered_pairs: list[tuple[str, str]] = []

    for k, v in query_pairs:
        kl = k.lower()
        if kl == "sslmode":
            if v.lower() in ("require", "verify-ca", "verify-full"):
                connect_args["ssl"] = ssl.create_default_context()
            elif v.lower() == "disable":
                connect_args["ssl"] = False
        elif kl == "channel_binding":
            # asyncpg does not accept channel_binding as a connect() kwarg
            continue
        else:
            filtered_pairs.append((k, v))

    clean_url = urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(filtered_pairs), parts.fragment)
    )
    return clean_url, connect_args


settings = get_settings()
async_database_url, engine_connect_args = _build_async_engine_config(settings.database_url)

engine = create_async_engine(
    async_database_url,
    connect_args=engine_connect_args,
    echo=False,
    pool_pre_ping=True,
    future=True,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async database session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
