"""Phase 3-6 tests: department recommendations, patient/staff/admin workspaces, RBAC, and analytics."""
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


def _hdr(client, email, password="Demo@12345"):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, r.json()["access_token"]


def test_department_filtering_excludes_hospitals_without_department(db_and_client):
    _db, client = db_and_client
    res = client.get(
        "/api/recommendations",
        params={"lat": 18.5204, "lng": 73.8567, "need": "general", "department": "Cardiology"},
    )
    assert res.status_code == 200
    data = res.json()
    ranked_ids = [r["hospital_id"] for r in data["ranked"]]
    excluded_reasons = {e["hospital_id"]: e["reason"] for e in data["excluded"]}
    # H001 (Sancheti) does not have Cardiology, so even though it is closest it must not be recommended
    assert "H001" not in ranked_ids
    assert "Cardiology" in excluded_reasons["H001"]
    assert "H002" in ranked_ids
    assert any("Cardiology" in reason for reason in data["ranked"][0]["reasons"])


def test_patient_workspace_saved_visits_and_notifications(db_and_client):
    _db, client = db_and_client
    p_hdr, p_tok = _hdr(client, "patient@example.com")
    s_hdr, _ = _hdr(client, "staff.a@example.com")

    # Save hospital
    assert client.post("/api/patient/saved-hospitals", json={"hospital_id": "H001", "label": "Primary"}, headers=p_hdr).status_code == 201
    saved = client.get("/api/patient/saved-hospitals", headers=p_hdr).json()
    assert saved["count"] == 1 and saved["saved_hospitals"][0]["hospital"]["hospital_id"] == "H001"

    # Visit request notifies hospital staff & updates patient on staff acknowledgement
    with client.websocket_connect(f"/ws/notifications?token={p_tok}") as p_ws:
        conn_msg = p_ws.receive_json()
        assert conn_msg["type"] == "connected"

        v_res = client.post(
            "/api/visits",
            json={"hospital_id": "H001", "need_type": "general", "note": "Arriving in 15 min"},
            headers=p_hdr,
        )
        assert v_res.status_code == 201
        visit_id = v_res.json()["visit"]["visit_id"]
        assert "not a confirmed medical appointment" in v_res.json()["disclaimer"].lower()

        # Staff receives notification
        s_notifs = client.get("/api/notifications", headers=s_hdr).json()
        assert s_notifs["unread_count"] >= 1

        # Staff acknowledges visit -> patient receives WS notification
        ack = client.patch(
            f"/api/visits/{visit_id}",
            json={"visit_status": "acknowledged", "staff_note": "Desk alerted"},
            headers=s_hdr,
        )
        assert ack.status_code == 200 and ack.json()["visit"]["visit_status"] == "acknowledged"
        ws_notif = p_ws.receive_json()
        assert ws_notif["type"] == "notification"
        assert ws_notif["notification"]["related_id"] == visit_id

    # Delete saved hospital
    assert client.delete("/api/patient/saved-hospitals/H001", headers=p_hdr).status_code == 200


def test_staff_departments_beds_and_history_isolation(db_and_client):
    _db, client = db_and_client
    s_hdr, _ = _hdr(client, "staff.a@example.com")

    # Cross-hospital forbidden
    assert client.get("/api/staff/hospitals/H002/departments", headers=s_hdr).status_code == 403

    # Create department
    dep = client.post(
        "/api/staff/hospitals/H001/departments",
        json={"department_name": "Pediatrics", "available_services": ["Pediatric ER"], "total_beds": 20, "occupied_beds": 5},
        headers=s_hdr,
    )
    assert dep.status_code == 201
    dept_id = dep.json()["department"]["department_id"]

    # Overfull department beds rejected
    bad_dept = client.post(
        "/api/staff/hospitals/H001/departments",
        json={"department_name": "ENT", "total_beds": 5, "occupied_beds": 8},
        headers=s_hdr,
    )
    assert bad_dept.status_code == 422

    # Bed inventory update with version conflict check
    beds = client.get("/api/staff/hospitals/H001/beds", headers=s_hdr).json()["bed_inventory"]
    gen = next(b for b in beds if b["inventory_id"] == "H001-INV-GENERAL")
    ok_upd = client.patch(
        "/api/staff/hospitals/H001/beds/H001-INV-GENERAL",
        json={"occupied_beds": 80, "expected_version": gen["version"], "change_reason": "Bed audit"},
        headers=s_hdr,
    )
    assert ok_upd.status_code == 200 and ok_upd.json()["bed_inventory"]["available_beds"] == 40

    conflict = client.patch(
        "/api/staff/hospitals/H001/beds/H001-INV-GENERAL",
        json={"occupied_beds": 85, "expected_version": gen["version"]},
        headers=s_hdr,
    )
    assert conflict.status_code == 409

    # Close department and check history
    assert client.patch(
        f"/api/staff/hospitals/H001/departments/{dept_id}",
        json={"department_status": "closed"},
        headers=s_hdr,
    ).status_code == 200
    hist = client.get("/api/staff/hospitals/H001/status-history", headers=s_hdr).json()
    assert hist["count"] >= 3


def test_admin_rbac_verification_audit_and_analytics(db_and_client):
    _db, client = db_and_client
    p_hdr, _ = _hdr(client, "patient@example.com")
    s_hdr, _ = _hdr(client, "staff.a@example.com")
    a_hdr, _ = _hdr(client, "admin@example.com")

    # Non-admins blocked from admin endpoints
    for hdr in (p_hdr, s_hdr):
        assert client.get("/api/admin/analytics", headers=hdr).status_code == 403
        assert client.get("/api/admin/audit-logs", headers=hdr).status_code == 403
        assert client.get("/api/admin/users", headers=hdr).status_code == 403

    # Admin creates new hospital & verifies
    created = client.post(
        "/api/admin/hospitals",
        json={
            "hospital_name": "Ruby Hall Clinic",
            "address": "Sassoon Road, Pune",
            "lat": 18.5335,
            "lng": 73.8772,
            "departments": ["Cardiology", "Emergency"],
            "total_general_beds": 100,
            "total_emergency_beds": 20,
            "is_simulated": True,
        },
        headers=a_hdr,
    )
    assert created.status_code == 201
    new_hid = created.json()["hospital"]["hospital_id"]

    ver = client.patch(
        f"/api/admin/hospitals/{new_hid}/verify",
        json={"verification_status": "verified", "reason": "Inspection complete"},
        headers=a_hdr,
    )
    assert ver.status_code == 200 and ver.json()["hospital"]["verification_status"] == "verified"

    # Analytics reflects real DB state
    analytics = client.get("/api/admin/analytics", headers=a_hdr).json()
    assert analytics["summary"]["total_hospitals"] == 6
    assert analytics["summary"]["total_status_changes"] >= 10
    assert len(analytics["occupancy_trends"]) >= 10

    # Audit logs inspection
    logs = client.get("/api/admin/audit-logs", headers=a_hdr).json()
    assert logs["total"] >= 10

    # Unauthenticated WS notifications rejected
    with pytest.raises(Exception):
        with client.websocket_connect("/ws/notifications"):
            pass


def test_nearby_departments_and_empty_analytics_range(db_and_client):
    _db, client = db_and_client
    a_hdr, _ = _hdr(client, "admin@example.com")

    nearby = client.get("/api/hospitals/nearby", params={"lat": 18.5204, "lng": 73.8567, "radius_km": 10}).json()
    assert nearby["count"] >= 1
    assert all(h["distance_km"] <= 10 for h in nearby["hospitals"])

    depts = client.get("/api/departments").json()
    assert "Cardiology" in depts["departments"] and "Trauma" in depts["departments"]

    # Future date range must return empty historical trends rather than fabricating points
    future_analytics = client.get(
        "/api/admin/analytics",
        params={"start_date": "2030-01-01T00:00:00Z", "end_date": "2030-01-02T00:00:00Z"},
        headers=a_hdr,
    ).json()
    assert future_analytics["occupancy_trends"] == []
    assert future_analytics["summary"]["total_status_changes"] == 0
