import pytest
from fastapi.testclient import TestClient

from app.auth import create_key
from app.db import connect
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LEDGER_DB", str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def keys(client):
    conn = connect()
    users = {"a": ("firm-a", "writer"), "b": ("firm-b", "writer"), "support": ("firm-a", "support")}
    result = {
        name: {"X-API-Key": create_key(conn, firm, name, role)}
        for name, (firm, role) in users.items()
    }
    conn.close()
    return result
