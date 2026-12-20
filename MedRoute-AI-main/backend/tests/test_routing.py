"""Phase 2 tests: integrated road routing endpoint, turn-by-turn steps, alternatives, error handling, and consent."""
import httpx
import pytest

mongomock = pytest.importorskip("mongomock")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import database  # noqa: E402
import routing_service  # noqa: E402
import seed_data  # noqa: E402


SAMPLE_OSRM_RESPONSE = {
    "code": "Ok",
    "routes": [
        {
            "distance": 4320.5,
            "duration": 660.2,
            "geometry": {
                "type": "LineString",
                "coordinates": [[73.8567, 18.5204], [73.854, 18.525], [73.852894, 18.529923]],
            },
            "legs": [
                {
                    "summary": "Jangli Maharaj Rd, Thube Park Rd",
                    "steps": [
                        {
                            "distance": 1200.0,
                            "duration": 180.0,
                            "name": "Jangli Maharaj Rd",
                            "maneuver": {"type": "depart", "modifier": "north", "location": [73.8567, 18.5204]},
                        },
                        {
                            "distance": 3120.5,
                            "duration": 480.2,
                            "name": "Thube Park Rd",
                            "maneuver": {"type": "turn", "modifier": "left", "location": [73.854, 18.525]},
                        },
                        {
                            "distance": 0.0,
                            "duration": 0.0,
                            "name": "Sancheti Hospital",
                            "maneuver": {"type": "arrive", "location": [73.852894, 18.529923]},
                        },
                    ],
                }
            ],
        },
        {
            "distance": 5100.0,
            "duration": 780.0,
            "geometry": {
                "type": "LineString",
                "coordinates": [[73.8567, 18.5204], [73.860, 18.526], [73.852894, 18.529923]],
            },
            "legs": [{"summary": "FC Road", "steps": []}],
        },
    ],
}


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


def test_routes_returns_geojson_steps_and_alternatives(db_and_client, monkeypatch):
    db, client = db_and_client

    class FakeResp:
        status_code = 200

        def json(self):
            return SAMPLE_OSRM_RESPONSE

    async def fake_get(self, url, params=None):
        return FakeResp()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    tok = client.post("/api/auth/login", json={"email": "patient@example.com", "password": "Demo@12345"}).json()["access_token"]
    res = client.get(
        "/api/routes",
        params={
            "origin_lat": 18.5204,
            "origin_lng": 73.8567,
            "dest_lat": 18.529923,
            "dest_lng": 73.852894,
            "mode": "driving",
            "hospital_id": "H001",
        },
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["provider"]["name"] == "osrm"
    assert body["primary_route"]["geometry"]["type"] == "LineString"
    assert body["primary_route"]["distance_km"] == 4.32
    assert body["primary_route"]["duration_minutes"] == 11
    assert len(body["primary_route"]["steps"]) == 3
    assert "Depart" in body["primary_route"]["steps"][0]["instruction"]
    assert len(body["alternatives"]) == 1

    # Consented patient route history is stored with coarse origin
    saved = list(db.route_history.find({"user_id": "UP001"}))
    assert len(saved) == 1
    assert saved[0]["hospital_id"] == "H001"
    assert saved[0]["approx_origin"] == {"lat": 18.52, "lng": 73.86}


def test_routes_does_not_fabricate_route_on_provider_failure(db_and_client, monkeypatch):
    _db, client = db_and_client

    async def fake_timeout(self, url, params=None):
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_timeout)

    res = client.get(
        "/api/routes",
        params={"origin_lat": 18.5204, "origin_lng": 73.8567, "dest_lat": 18.529923, "dest_lng": 73.852894},
    )
    assert res.status_code == 504
    body = res.json()
    assert "geometry" not in body
    assert "timed out" in body["detail"].lower()


def test_routes_does_not_save_history_without_consent(db_and_client, monkeypatch):
    db, client = db_and_client

    class FakeResp:
        status_code = 200

        def json(self):
            return SAMPLE_OSRM_RESPONSE

    async def fake_get(self, url, params=None):
        return FakeResp()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    reg = client.post(
        "/api/auth/register",
        json={"name": "No Consent", "email": "noconsent@example.com", "password": "Password@123", "route_history_consent": False},
    ).json()
    res = client.get(
        "/api/routes",
        params={"origin_lat": 18.52, "origin_lng": 73.85, "dest_lat": 18.53, "dest_lng": 73.85, "hospital_id": "H001"},
        headers={"Authorization": f"Bearer {reg['access_token']}"},
    )
    assert res.status_code == 200
    assert db.route_history.count_documents({"user_id": reg["user"]["user_id"]}) == 0


def test_routes_capabilities_and_unsupported_mode_rejected(db_and_client, monkeypatch):
    _db, client = db_and_client
    monkeypatch.delenv("ROUTING_SUPPORTED_MODES", raising=False)

    cap = client.get("/api/routes/capabilities")
    assert cap.status_code == 200
    assert cap.json()["supported_modes"] == ["driving"]

    # Walking must be rejected cleanly when only driving is enabled
    res = client.get(
        "/api/routes",
        params={"origin_lat": 18.52, "origin_lng": 73.85, "dest_lat": 18.53, "dest_lng": 73.85, "mode": "walking"},
    )
    assert res.status_code == 422
    assert "not enabled" in res.json()["detail"].lower()

    # Enabling walking via env allows it cleanly
    monkeypatch.setenv("ROUTING_SUPPORTED_MODES", "driving,walking")
    assert client.get("/api/routes/capabilities").json()["supported_modes"] == ["driving", "walking"]
