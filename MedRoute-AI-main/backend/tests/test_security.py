"""Phase 1 security tests: registration, token revocation on logout, suspended accounts, and RBAC."""
import pytest

mongomock = pytest.importorskip("mongomock")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import database  # noqa: E402
import seed_data  # noqa: E402


@pytest.fixture()
def db_and_client(monkeypatch):
    mc = mongomock.MongoClient(tz_aware=True)
    db = mc["medroute_db"]
    monkeypatch.setattr(database, "get_client", lambda: mc)
    auth.rate_limiter.reset()
    seed_data.seed(db, create_indexes=False)
    import main
    with TestClient(main.app) as c:
        yield db, c


def test_patient_registration_profile_and_logout_revocation(db_and_client):
    _db, client = db_and_client
    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Meera Kulkarni",
            "email": "meera@example.com",
            "password": "Password@123",
            "phone": "+91-9876543210",
            "route_history_consent": True,
        },
    )
    assert reg.status_code == 201
    data = reg.json()
    assert data["user"]["role"] == "patient"
    assert "password_hash" not in data["user"]
    tok = data["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    # Duplicate email rejected
    dup = client.post(
        "/api/auth/register",
        json={"name": "Meera 2", "email": "MEERA@example.com", "password": "Password@123"},
    )
    assert dup.status_code == 409

    # Profile read & update
    assert client.get("/api/auth/me", headers=headers).json()["user"]["name"] == "Meera Kulkarni"
    upd = client.patch("/api/auth/me", json={"route_history_consent": False}, headers=headers)
    assert upd.status_code == 200 and upd.json()["user"]["route_history_consent"] is False

    # Patient cannot call staff status patch
    assert client.patch("/api/hospitals/H001/status", json={}, headers=headers).status_code == 403

    # Logout revokes JWT immediately
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_suspended_user_cannot_login_or_use_existing_token(db_and_client):
    db, client = db_and_client
    login_res = client.post("/api/auth/login", json={"email": "patient@example.com", "password": "Demo@12345"})
    assert login_res.status_code == 200
    tok = login_res.json()["access_token"]

    db.users.update_one({"email": "patient@example.com"}, {"$set": {"account_status": "suspended"}})
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 403
    assert client.post("/api/auth/login", json={"email": "patient@example.com", "password": "Demo@12345"}).status_code == 403
