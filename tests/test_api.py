"""Integration tests for the IDRT FastAPI service (auth, security, ledger auth)."""
import os

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ["AUTO_CREATE_TABLES"] = "true"
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["IDEMPOTENCY_ENABLED"] = "false"
os.environ["ENVIRONMENT"] = "development"
os.environ["ALLOWED_HOSTS"] = '["*"]'
os.environ["JWT_SECRET_KEY"] = "MGdTvs6H-sa67wJx-aA9iV0fDMth5lTfO1rl0lpOGQgrzBbenMGy6xJWlP-1iQ2_"
os.environ["MFA_REQUIRED_FOR_PRIVILEGED"] = "false"

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    from services.api.main import app
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _register(client, email="user@example.com", password="Sup3rSecretPass!"):
    return client.post("/api/v1/auth/register", json={"email": email, "password": password})


def _auth_headers(client, email="user@example.com", password="Sup3rSecretPass!"):
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "healthy"


def test_security_headers(client):
    r = client.get("/api/v1/health")
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    assert r.headers.get("X-Frame-Options") == "DENY"
    assert "Content-Security-Policy" in r.headers
    assert r.headers.get("Referrer-Policy") == "no-referrer"


def test_public_pages(client):
    for p in ["/", "/about", "/docs", "/faq", "/security", "/status", "/terms", "/privacy", "/risk-disclosure", "/contact", "/app/login", "/app/register"]:
        r = client.get(p)
        assert r.status_code == 200, p
        assert "text/html" in r.headers["content-type"]
    assert client.get("/sitemap.xml").status_code == 200
    assert client.get("/robots.txt").status_code == 200


def test_register_login_me_flow(client):
    email = "flow@example.com"
    r = _register(client, email=email)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email"] == email
    assert body["roles"] == []
    assert body["mfa_enabled"] is False
    # no privileged roles assigned
    assert "DEFAULT_ADMIN_ROLE" not in body["roles"]
    h = _auth_headers(client, email=email)
    r = client.get("/api/v1/auth/me", headers=h)
    assert r.status_code == 200
    assert r.json()["email"] == email


def test_register_rejects_short_password(client):
    r = client.post("/api/v1/auth/register", json={"email": "short@example.com", "password": "short"})
    assert r.status_code == 422


def test_login_rejects_bad_password(client):
    _register(client, email="bad@example.com")
    r = client.post("/api/v1/auth/login", json={"email": "bad@example.com", "password": "WrongPassword123"})
    assert r.status_code == 401


def test_no_user_enumeration_on_unknown_email(client):
    r = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "Whatever12345"})
    assert r.status_code == 401
    assert r.json()["error"] == "Invalid email or password"


def test_login_throttling_lockout(client):
    _register(client, email="lock@example.com")
    for _ in range(6):
        r = client.post("/api/v1/auth/login", json={"email": "lock@example.com", "password": "WrongPassword123"})
        assert r.status_code in (401, 429)
    # even correct password now blocked while locked
    r = client.post("/api/v1/auth/login", json={"email": "lock@example.com", "password": "Sup3rSecretPass!"})
    assert r.status_code in (401, 429)


def test_me_requires_auth(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_ledger_requires_auth(client):
    assert client.get("/api/v1/ledger/accounts").status_code == 401
    assert client.post("/api/v1/ledger/accounts", json={"code": "1", "name": "x", "type": "ASSET"}).status_code == 401


def test_ledger_authenticated_read(client):
    _register(client, email="ledger@example.com")
    h = _auth_headers(client, email="ledger@example.com")
    r = client.get("/api/v1/ledger/accounts", headers=h)
    assert r.status_code == 200


def test_ledger_write_requires_admin(client):
    _register(client, email="nonadmin@example.com")
    h = _auth_headers(client, email="nonadmin@example.com")
    r = client.post("/api/v1/ledger/accounts", headers=h, json={"code": "9999", "name": "x", "type": "ASSET"})
    assert r.status_code == 403


def test_logout_revokes_session(client):
    _register(client, email="logout@example.com")
    h = _auth_headers(client, email="logout@example.com")
    assert client.get("/api/v1/auth/me", headers=h).status_code == 200
    assert client.post("/api/v1/auth/logout", headers=h).status_code in (200, 204)
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401


def test_refresh_token_type_enforced(client):
    _register(client, email="refresh@example.com")
    r = client.post("/api/v1/auth/login", json={"email": "refresh@example.com", "password": "Sup3rSecretPass!"})
    access = r.json()["access_token"]
    refresh_tok = r.json()["refresh_token"]
    # using an access token as refresh must fail
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": access})
    assert r.status_code == 401
    # real refresh works
    r2 = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_tok})
    assert r2.status_code == 200


def test_api_key_flow(client):
    _register(client, email="keys@example.com")
    h = _auth_headers(client, email="keys@example.com")
    r = client.post("/api/v1/auth/api-keys", headers=h, json={"name": "test", "scopes": ["read"]})
    assert r.status_code == 201, r.text
    key = r.json()["api_key"]
    assert key.startswith("idrt_")
    # authenticate with API key
    r = client.get("/api/v1/auth/me", headers={"X-API-Key": key})
    assert r.status_code == 200
    assert r.json()["email"] == "keys@example.com"


def test_mfa_setup_requires_auth(client):
    assert client.post("/api/v1/auth/mfa/setup").status_code == 401


def test_change_password_revokes_sessions(client):
    _register(client, email="pw@example.com")
    h = _auth_headers(client, email="pw@example.com")
    r = client.post("/api/v1/auth/change-password", headers=h, json={"current_password": "Sup3rSecretPass!", "new_password": "AnotherSecretPass1"})
    assert r.status_code in (200, 204)
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401


def test_contact_form(client):
    r = client.post("/api/v1/contact", json={"name": "A", "email": "a@b.com", "message": "hello"})
    assert r.status_code == 201


def test_no_secret_in_health(client):
    body = client.get("/api/v1/health").text.lower()
    assert "jwt" not in body and "secret" not in body
