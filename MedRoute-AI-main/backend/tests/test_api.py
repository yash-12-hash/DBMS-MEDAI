"""API flow tests using mongomock (no real MongoDB needed): pip install pytest mongomock httpx"""
import pytest

mongomock = pytest.importorskip("mongomock")
from fastapi.testclient import TestClient  # noqa: E402

import database  # noqa: E402
import seed_data  # noqa: E402


@pytest.fixture()
def client(monkeypatch):
    mc = mongomock.MongoClient(tz_aware=True)
    monkeypatch.setattr(database, "get_client", lambda: mc)
    seed_data.seed(mc["medroute_db"], create_indexes=False)
    import main
    with TestClient(main.app) as c:
        yield c


def login(client, email="staff.a@example.com", password="Demo@12345"):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def auth(client, **kw):
    return {"Authorization": f"Bearer {login(client, **kw).json()['access_token']}"}


def test_lists_five_simulated_hospitals(client):
    data = client.get("/api/hospitals").json()
    assert data["count"] == 5 and all(h["is_simulated"] for h in data["hospitals"])
    assert {h["data_status"] for h in data["hospitals"]} == {"live", "outdated"}


def test_login_rejects_bad_password(client):
    assert login(client, password="wrong").status_code == 401


def test_update_requires_auth_and_correct_hospital(client):
    assert client.patch("/api/hospitals/H001/status", json={}).status_code == 401
    assert client.patch("/api/hospitals/H002/status", json={"current_emergency_patients": 1}, headers=auth(client)).status_code == 403


def test_validation_rejects_overfull_beds(client):
    r = client.patch("/api/hospitals/H001/status", json={"occupied_general_beds": 999}, headers=auth(client))
    assert r.status_code == 422


def test_update_persists_recalculates_and_broadcasts(client):
    params = {"lat": 18.5204, "lng": 73.8567}
    before = {r["hospital_id"]: r["score"] for r in client.get("/api/recommendations", params=params).json()["ranked"]}
    with client.websocket_connect("/ws/hospitals") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot" and len(snap["hospitals"]) == 5
        r = client.patch("/api/hospitals/H001/status", json={"current_emergency_patients": 38}, headers=auth(client))
        assert r.status_code == 200
        msg = ws.receive_json()
        assert msg["type"] == "hospital_update"
        h = msg["hospital"]
        assert h["hospital_id"] == "H001" and h["crowd_level"] == "high" and h["crowd_index"] == 95.0
    assert client.get("/api/hospitals/H001").json()["hospital"]["crowd_level"] == "high"
    after = {r["hospital_id"]: r["score"] for r in client.get("/api/recommendations", params=params).json()["ranked"]}
    assert after["H001"] < before["H001"]  # ranking recalculated after the crowd change


def test_republish_refreshes_outdated_hospital(client):
    r = client.patch("/api/hospitals/H005/status", json={}, headers=auth(client, email="staff.e@example.com"))
    assert r.json()["hospital"]["data_status"] == "live"
