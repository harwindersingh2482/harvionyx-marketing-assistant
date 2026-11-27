"""A locked SQLite database (background job writing) gives the owner a plain 503, not a bare 500."""

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.main import create_app


def _client_raising(message: str) -> TestClient:
    app = create_app()

    @app.get("/api/_boom")
    def boom():
        raise OperationalError("UPDATE x", {}, Exception(message))

    return TestClient(app, raise_server_exceptions=False, base_url="http://127.0.0.1")


def test_locked_database_is_a_friendly_503():
    r = _client_raising("database is locked").get("/api/_boom")
    assert r.status_code == 503
    assert r.headers["retry-after"] == "5"
    assert "busy with a background task" in r.json()["detail"]


def test_other_database_errors_stay_500_without_details():
    r = _client_raising("no such table: secret_internal_name").get("/api/_boom")
    assert r.status_code == 500
    assert "secret_internal_name" not in r.text
