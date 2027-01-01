"""Database connection shared by every component.

- Base:        parent class for all table models (shared and c1_..c4_)
- engine:      the connection pool to PostgreSQL + PostGIS
- get_db():    FastAPI dependency that gives a session per request
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from src.config import DATABASE_URL


class Base(DeclarativeBase):
    pass


# pool_pre_ping: check a connection is alive before using it (survives db restarts)
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()