"""Shared fixtures. Every test gets its own throwaway in-memory database, so
tests never touch hisaab.db and never affect each other."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, get_db
from main import app
from seed import seed_categories


@pytest.fixture
def session_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    with factory() as db:
        seed_categories(db)
    yield factory
    engine.dispose()


@pytest.fixture
def client(session_factory):
    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    # No `with` block on purpose: the startup hook would seed the real database.
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def cat(client):
    """Category name -> id, e.g. cat["Food"]."""
    return {c["name"]: c["id"] for c in client.get("/categories").json()}


@pytest.fixture
def make_tx(client, cat):
    """Create a transaction through the API and return the response JSON."""

    def _make(amount, type_, category, date, note=None):
        res = client.post(
            "/transactions",
            json={"amount": amount, "type": type_, "category_id": cat[category], "note": note, "date": date},
        )
        assert res.status_code == 201, res.text
        return res.json()

    return _make
