from functools import lru_cache
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from app.core.config import get_settings


@lru_cache
def get_engine():
    url = get_settings().database_url
    if not url:
        raise RuntimeError('DATABASE_URL is not configured')
    return create_engine(url.replace('postgresql://', 'postgresql+psycopg://', 1), pool_pre_ping=True)


def SessionLocal():
    return Session(get_engine())


def get_db():
    with Session(get_engine()) as session:
        yield session
