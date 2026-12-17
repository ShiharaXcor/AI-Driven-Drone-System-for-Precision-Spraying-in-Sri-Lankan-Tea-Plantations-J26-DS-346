"""Shared pytest fixtures for the whole backend (all components)."""
import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session


@pytest.fixture
def db_session():
    """A database session whose changes are ALWAYS rolled back after the test,
    so tests never leave data behind. Skips the test if no database is running."""
    from src.database import engine

    try:
        connection = engine.connect()
    except OperationalError:
        pytest.skip("Database not available (start it with: docker compose up -d)")

    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()