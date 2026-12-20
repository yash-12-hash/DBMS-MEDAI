"""Phase 1 tests: migrations, optimistic concurrency control, transaction fallback, and normalized collections."""
from datetime import datetime, timezone

import pytest

mongomock = pytest.importorskip("mongomock")
from fastapi.testclient import TestClient  # noqa: E402

import database  # noqa: E402
import migrations  # noqa: E402
import seed_data  # noqa: E402


@pytest.fixture()
def db_and_client(monkeypatch):
    mc = mongomock.MongoClient(tz_aware=True)
    db = mc["medroute_db"]
    monkeypatch.setattr(database, "get_client", lambda: mc)
    seed_data.seed(db, create_indexes=False)
    import main
    with TestClient(main.app) as c:
        yield db, c


def _login(client, email="staff.a@example.com", password="Demo@12345"):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_seed_creates_normalized_collections_and_roles(db_and_client):
    db, client = db_and_client
    assert db.hospitals.count_documents({}) == 5
    assert db.departments.count_documents({}) == 15
    assert db.bed_inventory.count_documents({}) == 10
    assert db.hospital_status.count_documents({}) == 5
    assert db.status_history.count_documents({}) == 10
    assert db.users.count_documents({"role": "patient"}) == 1
    assert db.users.count_documents({"role": "admin"}) == 1
    assert db.users.count_documents({"role": "hospital_staff"}) == 5
    health = client.get("/api/health").json()
    assert health["database"] == "connected"
    assert health["transactions"] == "standalone_fallback"


def test_optimistic_concurrency_rejects_stale_version(db_and_client):
    db, client = db_and_client
    tok = _login(client).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    first = client.patch(
        "/api/hospitals/H001/status",
        json={"current_emergency_patients": 15, "expected_version": 1, "change_reason": "Shift handoff"},
        headers=headers,
    )
    assert first.status_code == 200
    assert first.json()["hospital"]["version"] == 2

    # Second writer still holding stale version=1 must get 409 Conflict
    stale = client.patch(
        "/api/hospitals/H001/status",
        json={"current_emergency_patients": 18, "expected_version": 1},
        headers=headers,
    )
    assert stale.status_code == 409
    assert db.hospitals.find_one({"hospital_id": "H001"})["current_emergency_patients"] == 15

    # Normalized hospital_status, bed_inventory, and status_history all stay in sync
    hs = db.hospital_status.find_one({"hospital_id": "H001"})
    assert hs["version"] == 2 and hs["current_emergency_patients"] == 15
    latest_hist = db.status_history.find({"hospital_id": "H001"}).sort("timestamp", -1).limit(1)[0]
    assert latest_hist["change_reason"] == "Shift handoff"
    assert latest_hist["changed_by"] == "U001"


def test_compensating_rollback_on_partial_failure(monkeypatch):
    mc = mongomock.MongoClient(tz_aware=True)
    db = mc["medroute_db"]
    seed_data.seed(db, create_indexes=False)

    orig_hosp = db.hospitals.find_one({"hospital_id": "H001"})
    assert orig_hosp["version"] == 1

    def broken_write(_session):
        db.hospitals.update_one({"hospital_id": "H001"}, {"$set": {"version": 2, "current_emergency_patients": 99}})
        raise RuntimeError("Simulated mid-write failure")

    def rollback():
        db.hospitals.update_one(
            {"hospital_id": "H001", "version": 2},
            {"$set": {"version": 1, "current_emergency_patients": orig_hosp["current_emergency_patients"]}},
        )

    with pytest.raises(RuntimeError):
        database.run_with_transaction_or_fallback(db, broken_write, rollback_fn=rollback)

    after = db.hospitals.find_one({"hospital_id": "H001"})
    assert after["version"] == 1
    assert after["current_emergency_patients"] == orig_hosp["current_emergency_patients"]


def test_non_destructive_migration_preserves_existing_data():
    mc = mongomock.MongoClient(tz_aware=True)
    db = mc["medroute_db"]
    now = datetime.now(timezone.utc)
    db.users.insert_one({
        "user_id": "ULEGACY",
        "name": "Legacy Staff",
        "email": "legacy@example.com",
        "password_hash": "hash",
        "authorized_hospital_id": "H999",
    })
    db.hospitals.insert_one({
        "hospital_id": "H999",
        "hospital_name": "Legacy Hospital",
        "address": "Pune",
        "departments": ["Cardiology"],
        "location": {"type": "Point", "coordinates": [73.85, 18.52]},
        "staffed_patient_capacity": 10,
        "current_emergency_patients": 2,
        "total_general_beds": 20,
        "occupied_general_beds": 5,
        "total_emergency_beds": 5,
        "occupied_emergency_beds": 1,
        "emergency_available": True,
        "last_updated": now,
    })

    res = migrations.migrate_database(db)
    assert res["users_updated"] == 1
    assert res["hospitals_updated"] == 1
    assert res["departments_created"] == 1
    assert res["bed_inventory_created"] == 2
    assert res["hospital_status_created"] == 1
    # Existing fields preserved
    u = db.users.find_one({"user_id": "ULEGACY"})
    assert u["role"] == "hospital_staff" and u["account_status"] == "active"
    h = db.hospitals.find_one({"hospital_id": "H999"})
    assert h["hospital_name"] == "Legacy Hospital" and h["version"] == 1


def test_require_transactions_fails_explicitly_on_standalone(db_and_client, monkeypatch):
    _db, client = db_and_client
    monkeypatch.setenv("REQUIRE_TRANSACTIONS", "true")
    tok = _login(client).json()["access_token"]
    res = client.patch(
        "/api/hospitals/H001/status",
        json={"current_emergency_patients": 14},
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert res.status_code == 503
    assert "replica set" in res.json()["detail"].lower()


def test_replica_set_transaction_path_commits_and_aborts_on_error(monkeypatch):
    mc = mongomock.MongoClient(tz_aware=True)
    db = mc["medroute_db"]
    seed_data.seed(db, create_indexes=False)

    monkeypatch.setattr(database, "supports_transactions", lambda _cli=None: True)

    class FakeSession:
        def __init__(self):
            self.committed = False
            self.aborted = False

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def with_transaction(self, cb):
            try:
                res = cb(None)
                self.committed = True
                return res
            except Exception:
                self.aborted = True
                raise

    fake_session = FakeSession()
    monkeypatch.setattr(mc, "start_session", lambda: fake_session, raising=False)

    mode, out = database.run_with_transaction_or_fallback(db, lambda _s: "ok")
    assert mode == "mongodb_transaction" and out == "ok" and fake_session.committed

    bad_session = FakeSession()
    monkeypatch.setattr(mc, "start_session", lambda: bad_session, raising=False)
    with pytest.raises(RuntimeError):
        database.run_with_transaction_or_fallback(db, lambda _s: (_ for _ in ()).throw(RuntimeError("tx fail")))
    assert bad_session.aborted


def test_admin_verify_enforces_optimistic_version_and_rolls_back(db_and_client, monkeypatch):
    db, client = db_and_client
    a_tok = _login(client, email="admin@example.com").json()["access_token"]
    hdr = {"Authorization": f"Bearer {a_tok}"}

    ok = client.patch(
        "/api/admin/hospitals/H001/verify",
        json={"verification_status": "verified", "operating_status": "limited", "expected_version": 1},
        headers=hdr,
    )
    assert ok.status_code == 200 and ok.json()["hospital"]["version"] == 2
    assert db.hospital_status.find_one({"hospital_id": "H001"})["operating_status"] == "limited"

    stale = client.patch(
        "/api/admin/hospitals/H001/verify",
        json={"verification_status": "suspended", "expected_version": 1},
        headers=hdr,
    )
    assert stale.status_code == 409


def test_rollback_deletes_newly_created_records_and_preserves_concurrent_ones(db_and_client, monkeypatch):
    db, client = db_and_client
    import main

    # Remove pre-existing hospital_status and bed_inventory for H001 so apply_status_update upserts new ones
    db.hospital_status.delete_many({"hospital_id": "H001"})
    db.bed_inventory.delete_many({"hospital_id": "H001"})
    orig_hosp = db.hospitals.find_one({"hospital_id": "H001"}, {"_id": 0})
    hist_count_before = db.status_history.count_documents({"hospital_id": "H001"})

    orig_insert = db.status_history.insert_one

    def fail_on_history(*args, **kwargs):
        raise RuntimeError("Simulated audit write failure")

    monkeypatch.setattr(db.status_history, "insert_one", fail_on_history)
    with pytest.raises(RuntimeError):
        main.apply_status_update("H001", {"current_emergency_patients": 25}, {"user_id": "U001"})
    monkeypatch.setattr(db.status_history, "insert_one", orig_insert)

    # Newly upserted hospital_status & bed_inventory from the failed operation must be removed, not orphaned
    assert db.hospital_status.count_documents({"hospital_id": "H001"}) == 0
    assert db.bed_inventory.count_documents({"hospital_id": "H001"}) == 0
    assert db.status_history.count_documents({"hospital_id": "H001"}) == hist_count_before
    restored = db.hospitals.find_one({"hospital_id": "H001"}, {"_id": 0})
    assert restored["version"] == orig_hosp["version"]
    assert restored["current_emergency_patients"] == orig_hosp["current_emergency_patients"]


def test_create_department_conflict_does_not_delete_concurrent_department(db_and_client, monkeypatch):
    db, client = db_and_client
    from pymongo.errors import DuplicateKeyError

    s_tok = _login(client, email="staff.a@example.com").json()["access_token"]
    hdr = {"Authorization": f"Bearer {s_tok}"}
    orig_insert = db.departments.insert_one

    def simulate_concurrent_insert_race(doc, *args, **kwargs):
        # Another concurrent request won the race and inserted H001-DEP-NEUROLOGY right before us
        orig_insert({**doc, "available_services": ["Concurrent Winner"]})
        raise DuplicateKeyError("duplicate key")

    monkeypatch.setattr(db.departments, "insert_one", simulate_concurrent_insert_race)
    res = client.post(
        "/api/staff/hospitals/H001/departments",
        json={"department_name": "Neurology", "total_beds": 5, "occupied_beds": 1},
        headers=hdr,
    )
    assert res.status_code == 409
    monkeypatch.setattr(db.departments, "insert_one", orig_insert)

    # Concurrent winner's department must NOT be deleted by our failed request's rollback
    winner = db.departments.find_one({"hospital_id": "H001", "department_name": "Neurology"})
    assert winner is not None and winner["available_services"] == ["Concurrent Winner"]


def test_admin_create_hospital_cleans_up_all_collections_on_failure(db_and_client, monkeypatch):
    db, client = db_and_client
    a_tok = _login(client, email="admin@example.com").json()["access_token"]
    before_h = db.hospitals.count_documents({})
    before_d = db.departments.count_documents({})
    before_b = db.bed_inventory.count_documents({})
    before_hs = db.hospital_status.count_documents({})

    def fail_hist(*args, **kwargs):
        raise RuntimeError("history insert failure")

    monkeypatch.setattr(db.status_history, "insert_one", fail_hist)
    with pytest.raises(RuntimeError):
        client.post(
            "/api/admin/hospitals",
            json={
                "hospital_name": "Failed Hospital",
                "address": "Test Road, Pune",
                "lat": 18.52,
                "lng": 73.85,
                "departments": ["Cardiology", "ICU"],
                "total_general_beds": 20,
                "total_emergency_beds": 5,
            },
            headers={"Authorization": f"Bearer {a_tok}"},
        )

    assert db.hospitals.count_documents({}) == before_h
    assert db.departments.count_documents({}) == before_d
    assert db.bed_inventory.count_documents({}) == before_b
    assert db.hospital_status.count_documents({}) == before_hs


def test_schema_validators_and_indexes_cover_all_core_collections():
    expected_collections = {
        "users", "hospitals", "departments", "bed_inventory", "hospital_status",
        "status_history", "visits", "saved_hospitals", "route_history", "notifications",
    }
    assert expected_collections.issubset(set(database.COLLECTION_VALIDATORS.keys()))
    for coll in expected_collections:
        schema = database.COLLECTION_VALIDATORS[coll]["$jsonSchema"]
        assert schema["bsonType"] == "object" and len(schema["required"]) >= 1

    mc = mongomock.MongoClient(tz_aware=True)
    db = mc["medroute_db"]
    database.ensure_indexes(db)
    assert "location_2dsphere" in db.hospitals.index_information()
    assert "email_1" in db.users.index_information()
    assert "expires_at_1" in db.route_history.index_information()
