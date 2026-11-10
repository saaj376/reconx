"""Lazy pooled database access; each request owns a session."""
from collections.abc import Generator
from functools import lru_cache
import simplejson
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session
from app.core.config import get_settings

@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(settings.database_url, json_serializer=lambda value: simplejson.dumps(value, use_decimal=True), json_deserializer=lambda value: simplejson.loads(value, use_decimal=True), pool_pre_ping=True,
                         pool_size=settings.db_pool_size, max_overflow=settings.db_max_overflow,
                         pool_timeout=10, pool_recycle=1800, connect_args={"connect_timeout": 3})

def get_db() -> Generator[Session, None, None]:
    # Services explicitly commit successful writes; uncommitted work is rolled back.
    with Session(get_engine()) as session:
        yield session
