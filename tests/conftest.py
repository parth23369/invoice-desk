import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def fresh_env(monkeypatch, tmp_path):
    """Every test gets its own database and cache and never calls the real Groq API."""
    monkeypatch.setenv("INVOICE_DESK_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("EXTRACTION_MODE", "offline")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    from invoicedesk import config

    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(config, "RUNTIME_DIR", tmp_path / "runtime")
    yield


def sample_bytes(name: str) -> bytes:
    from invoicedesk import config

    return (config.SAMPLES_DIR / name).read_bytes()
