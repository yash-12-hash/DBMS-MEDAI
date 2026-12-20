"""Seeds MongoDB with FIVE simulated Pune hospitals, normalized collections, and demo accounts.

Usage (from backend/):  python seed_data.py
WARNING: resets simulated prototype collections first.
Coordinates and addresses are from OpenStreetMap; bed/crowd/history figures are prototype demo data.
"""
import os
from datetime import datetime, timedelta, timezone

import bcrypt

from database import apply_schema_validators, ensure_indexes, get_db
from migrations import migrate_database
from models import derive

# id, name, address, (lng, lat), facility_type, departments, capacity, ED patients, gen total/occ, ER total/occ, emergency?, mins ago, phone
SIMULATED = [
    (
        "H001", "Sancheti Hospital", "11/12 Thube Park Road, Shivajinagar, Pune 411005",
        (73.852894, 18.529923), "Multi-speciality & Trauma", ["Trauma", "Orthopaedics", "ICU"],
        40, 12, 120, 78, 20, 6, True, 2, "+91-20-28999999",
    ),  # low crowd (30%)
    (
        "H002", "Deenanath Mangeshkar Hospital", "Maai Mangeshkar Path, Erandwane, Pune 411004",
        (73.832798, 18.501854), "Tertiary Care Hospital", ["Emergency", "Cardiology", "Neurology"],
        50, 30, 200, 185, 30, 22, True, 4, "+91-20-40151000",
    ),  # moderate (60%)
    (
        "H003", "Jehangir Hospital", "Bund Garden Road, Sangamwadi, Pune 411001",
        (73.876650, 18.530344), "Multi-speciality Hospital", ["Critical Care", "Cardiology", "Trauma"],
        30, 29, 80, 52, 15, 15, True, 1, "+91-20-66819999",
    ),  # high (96.7%), ER beds full
    (
        "H004", "Manipal Hospital Kharadi", "Mundhwa - Kharadi Road, Mundhwa, Pune 411001",
        (73.935563, 18.541182), "Multi-speciality Hospital", ["General Medicine", "Surgery", "Diagnostics"],
        60, 20, 150, 60, 25, 4, False, 3, "+91-20-68138888",
    ),  # emergency service off
    (
        "H005", "Jupiter Hospital", "Pimple Nilakh Road, Baner, Pune 411001",
        (73.786009, 18.565664), "Quaternary Care Hospital", ["Emergency", "ICU", "Cardiology"],
        25, 15, 60, 30, 10, 5, True, 180, "+91-20-27992799",
    ),  # outdated -> grey
]
STAFF_EMAIL = "staff.{n}@example.com"


def build_hospital(row, now):
    hid, name, address, (lng, lat), facility_type, departments, cap, pts, gt, go, et, eo, em, mins = row[:14]
    phone = row[14] if len(row) > 14 else "+91-20-00000000"
    status = {
        "staffed_patient_capacity": cap, "current_emergency_patients": pts,
        "total_general_beds": gt, "occupied_general_beds": go,
        "total_emergency_beds": et, "occupied_emergency_beds": eo,
        "emergency_available": em,
    }
    ts = now - timedelta(minutes=mins)
    return {
        "hospital_id": hid,
        "hospital_name": name,
        "address": address,
        "facility_type": facility_type,
        "departments": departments,
        "location": {"type": "Point", "coordinates": [lng, lat]},  # GeoJSON: longitude first
        "contact_info": {"phone": phone, "email": f"desk@{hid.lower()}.example.com"},
        "verification_status": "verified",
        "operating_status": "operational",
        "version": 1,
        **status, **derive(status),
        "last_updated": ts,
        "created_at": now - timedelta(days=7),
        "updated_at": ts,
        "is_simulated": True,
    }


def _hash(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def seed(db, create_indexes=True):
    now = datetime.now(timezone.utc)
    staff_pw = os.getenv("DEMO_STAFF_PASSWORD", "Demo@12345")
    patient_pw = os.getenv("DEMO_PATIENT_PASSWORD", "Demo@12345")
    admin_pw = os.getenv("DEMO_ADMIN_PASSWORD", "Demo@12345")

    collections_to_reset = (
        "hospitals", "users", "status_history", "departments", "bed_inventory",
        "hospital_status", "visits", "saved_hospitals", "route_history", "notifications", "revoked_tokens",
    )
    for coll in collections_to_reset:
        db[coll].delete_many({})
    if create_indexes:
        ensure_indexes(db)
        apply_schema_validators(db)

    hospitals = [build_hospital(r, now) for r in SIMULATED]
    staff_hash = _hash(staff_pw)
    users = []
    for i, row in enumerate(SIMULATED, 1):
        users.append({
            "user_id": f"U{i:03d}",
            "name": f"{row[1]} Staff",
            "email": STAFF_EMAIL.format(n="abcde"[i - 1]),
            "password_hash": staff_hash,
            "role": "hospital_staff",
            "authorized_hospital_id": row[0],
            "phone": row[14],
            "account_status": "active",
            "route_history_consent": False,
            "created_at": now,
            "updated_at": now,
        })

    users.append({
        "user_id": "UP001",
        "name": "Aarav Deshmukh (Demo Patient)",
        "email": "patient@example.com",
        "password_hash": _hash(patient_pw),
        "role": "patient",
        "authorized_hospital_id": None,
        "phone": "+91-9800000001",
        "account_status": "active",
        "route_history_consent": True,
        "created_at": now,
        "updated_at": now,
    })
    users.append({
        "user_id": "UA001",
        "name": "Network Administrator",
        "email": "admin@example.com",
        "password_hash": _hash(admin_pw),
        "role": "admin",
        "authorized_hospital_id": None,
        "phone": "+91-20-11223344",
        "account_status": "active",
        "route_history_consent": False,
        "created_at": now,
        "updated_at": now,
    })

    db.hospitals.insert_many(hospitals)
    db.users.insert_many(users)
    migrate_database(db)

    # Seed baseline simulated status_history records for audit & historical analytics
    history_rows = []
    for i, h in enumerate(hospitals, 1):
        staff_id = f"U{i:03d}"
        for offset_hrs, delta in ((6, -2), (3, 1)):
            ts = now - timedelta(hours=offset_hrs)
            prev_pts = max(0, h["current_emergency_patients"] + delta - 1)
            upd_pts = max(0, h["current_emergency_patients"] + delta)
            prev_snap = {
                "staffed_patient_capacity": h["staffed_patient_capacity"],
                "current_emergency_patients": prev_pts,
                "total_general_beds": h["total_general_beds"],
                "occupied_general_beds": h["occupied_general_beds"],
                "total_emergency_beds": h["total_emergency_beds"],
                "occupied_emergency_beds": h["occupied_emergency_beds"],
                "emergency_available": h["emergency_available"],
                "available_general_beds": h["available_general_beds"],
                "available_emergency_beds": h["available_emergency_beds"],
            }
            upd_snap = {**prev_snap, "current_emergency_patients": upd_pts}
            history_rows.append({
                "hospital_id": h["hospital_id"],
                "changed_by": staff_id,
                "updated_by": staff_id,
                "previous_values": prev_snap,
                "previous_status": prev_snap,
                "updated_values": upd_snap,
                "updated_status": upd_snap,
                "timestamp": ts,
                "updated_at": ts,
                "change_reason": "Simulated baseline shift report",
                "is_simulated": True,
            })
    if history_rows:
        db.status_history.insert_many(history_rows)

    return len(hospitals), users


if __name__ == "__main__":
    n, users = seed(get_db())
    print(f"Seeded {n} simulated hospitals and {len(users)} demo accounts (staff, patient, admin).")
    for u in users:
        print(f"  [{u['role']:<14}] {u['email']:<24} -> {u['authorized_hospital_id'] or '-'}")
    print("Password: Demo@12345 (or DEMO_*_PASSWORD from .env)")
