from datetime import datetime, timedelta, timezone

import pytest

from models import classify_crowd, compute_crowd_index, derive, serialize_hospital, validate_status
from ranking import haversine_km, rank_hospitals
from seed_data import SIMULATED, build_hospital


def test_crowd_boundaries():
    assert classify_crowd(compute_crowd_index(39, 100)) == "low"
    assert classify_crowd(compute_crowd_index(40, 100)) == "moderate"
    assert classify_crowd(compute_crowd_index(75, 100)) == "moderate"
    assert classify_crowd(compute_crowd_index(76, 100)) == "high"


def test_invalid_capacity_is_unknown():
    assert compute_crowd_index(10, 0) is None
    assert compute_crowd_index(10, None) is None
    assert classify_crowd(None) == "unknown"


def test_validation_and_derived_beds():
    ok = dict(staffed_patient_capacity=10, current_emergency_patients=2, total_general_beds=10,
              occupied_general_beds=4, total_emergency_beds=5, occupied_emergency_beds=1, emergency_available=True)
    assert validate_status(ok) == []
    assert derive(ok)["available_general_beds"] == 6
    assert validate_status({**ok, "occupied_general_beds": 11})
    assert validate_status({**ok, "occupied_emergency_beds": 6})
    assert validate_status({**ok, "current_emergency_patients": -1})


def test_haversine_pune_sanity():
    assert 4 < haversine_km(18.5204, 73.8567, 18.5679, 73.9143) < 9


def _seeded():
    now = datetime.now(timezone.utc)
    return [serialize_hospital(build_hospital(r, now), now) for r in SIMULATED], now


def test_ranking_filters_and_orders():
    hospitals, now = _seeded()
    res = rank_hospitals(hospitals, 18.5204, 73.8567, "emergency", 25, now)
    ids = [r["hospital_id"] for r in res["ranked"]]
    reasons = {e["hospital_id"]: e["reason"] for e in res["excluded"]}
    assert "H004" in reasons and "unavailable" in reasons["H004"]      # ER service off
    assert "H003" in reasons and "No free emergency" in reasons["H003"]  # ER beds full
    assert "H005" in reasons and "outdated" in reasons["H005"]         # stale data
    assert ids[0] == "H001"                                            # low crowd + near
    assert all(r["explanation"] for r in res["ranked"])


def test_no_suitable_hospital_message():
    hospitals, now = _seeded()
    res = rank_hospitals(hospitals, 28.6, 77.2, "emergency", 25, now)  # Delhi
    assert res["ranked"] == [] and "No suitable hospital" in res["message"]
