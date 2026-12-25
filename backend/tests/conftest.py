"""Set up test storage before importing app.db.database (engine created at import)."""
import os
import tempfile

import pytest

_storage = tempfile.TemporaryDirectory(prefix="novapilot-tests-")
os.environ["STORAGE_DIR"] = _storage.name
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", help="Run external API tests using .env (may cost credits)")


@pytest.fixture(scope="session", autouse=True)
def isolated_storage():
    from app.db.database import engine, init_db
    from app.core.config import get_settings
    from pathlib import Path

    assert get_settings().storage_root == Path(_storage.name)
    init_db()
    yield
    engine.dispose()
    _storage.cleanup()
