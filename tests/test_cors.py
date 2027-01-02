"""P6-T07: CORS allowlist so the local web app (browser on :3100) can call the
live API on :8000 — the first real browser→API integration; every earlier
e2e spec intercepts routes with fixtures, so cross-origin behaviour was never
exercised before the live UC recordings.

The allowlist is explicit (default: the local dev web origins). A request
from any other Origin gets no ``Access-Control-Allow-Origin`` header, so the
browser blocks it — the API never becomes an open relay by accident.
"""
from __future__ import annotations

import socket
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.main import create_app

# Captured before conftest patches them: the ASGI in-process transport needs a
# working event-loop self-pipe on Windows. These requests make no outbound calls.
_REAL = (socket.create_connection, socket.socket.connect, socket.socket.connect_ex)


@pytest.fixture(autouse=True)
def _restore_sockets_for_asgi(monkeypatch):
    monkeypatch.setattr(socket, "create_connection", _REAL[0])
    monkeypatch.setattr(socket.socket, "connect", _REAL[1])
    monkeypatch.setattr(socket.socket, "connect_ex", _REAL[2])


class _UnusedRepo:
    """No route method is reached: these tests probe middleware behaviour on
    simple GETs and preflights, which never touch the repository."""


def client() -> TestClient:
    settings = Settings(
        environment="test",
        fixtures_only=True,
        development_user_id="dev-local",
        log_level="INFO",
    )
    app = create_app(settings, _UnusedRepo(), storage_root=Path("storage-test-unused"))
    return TestClient(app)


DEV_ORIGIN = "http://127.0.0.1:3100"


def test_allowed_origin_gets_cors_headers():
    response = client().get("/", headers={"Origin": DEV_ORIGIN})
    assert response.headers.get("access-control-allow-origin") == DEV_ORIGIN


def test_preflight_from_allowed_origin_passes():
    response = client().options(
        "/chat",
        headers={
            "Origin": DEV_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == DEV_ORIGIN
    assert "POST" in response.headers.get("access-control-allow-methods", "")
    assert "content-type" in response.headers.get("access-control-allow-headers", "").lower()


def test_disallowed_origin_gets_no_cors_header():
    response = client().get("/", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in response.headers


def test_request_without_origin_is_untouched():
    response = client().get("/")
    assert "access-control-allow-origin" not in response.headers