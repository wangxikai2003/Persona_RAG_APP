"""Pytest fixtures shared by API tests."""

from __future__ import annotations

import pytest

from app.main import app
from app.services.db_registry_service import DatabaseRegistryService


@pytest.fixture(autouse=True)
def _isolate_database_registry(tmp_path):
    """Each test gets its own registry file — never persist into backend/data/databases.json."""
    db_file = tmp_path / "databases.json"
    app.state.runtime.db_registry = DatabaseRegistryService(storage_path=str(db_file))
    yield
