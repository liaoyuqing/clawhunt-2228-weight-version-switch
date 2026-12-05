from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


def build_engine(url: str | None = None):
    target = url or settings.database_url
    options: dict = {"pool_pre_ping": True}
    if target.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
    return create_engine(target, **options)


engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()