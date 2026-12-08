"""Database connection and session handling.

The database URL comes from the DATABASE_URL environment variable so the same
code works locally (SQLite file) and in deployment (a persistent disk path or
PostgreSQL later). It defaults to a local SQLite file.
"""
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./hisaab.db")

# SQLite only allows a connection to be used by the thread that created it.
# FastAPI serves requests from a thread pool, so we relax that check for SQLite.
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


def get_db():
    """FastAPI dependency: one session per request, always closed afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
