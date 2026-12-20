"""Non-destructive idempotent database migration helpers."""
from datetime import datetime, timezone

from models import derive

DEFAULT_DEPT_SERVICES = {
    "Trauma": ["24/7 Trauma Bay", "Fracture Care", "Emergency Surgery"],
    "Orthopaedics": ["Joint Care", "Spine Unit", "Rehabilitation"],
    "ICU": ["Critical Care Monitoring", "Ventilator Support"],
    "Emergency": ["24/7 Emergency Triage", "Resuscitation", "Acute Stabilization"],
    "Cardiology": ["ECG & Cath Lab", "Cardiac Care Unit"],
    "Neurology": ["Stroke Unit", "Neuro ICU"],
    "Critical Care": ["Multi-organ Support", "High Dependency Unit"],
    "General Medicine": ["Inpatient Wards", "Internal Medicine"],
    "Surgery": ["General Surgery", "Post-Op Recovery"],
    "Diagnostics": ["CT & MRI", "Pathology Lab"],
}


def slug_dept_id(hospital_id: str, dept_name: str) -> str:
    clean = "".join(ch for ch in dept_name.upper() if ch.isalnum())[:12]
    return f"{hospital_id}-DEP-{clean}"


def migrate_database(db) -> dict:
    """Safely backfill normalized collections & fields without overwriting existing user data."""
    now = datetime.now(timezone.utc)
    counts = {
        "users_updated": 0,
        "hospitals_updated": 0,
        "departments_created": 0,
        "bed_inventory_created": 0,
        "hospital_status_created": 0,
        "history_normalized": 0,
    }

    for u in db.users.find({}):
        patch = {}
        if not u.get("role"):
            patch["role"] = "hospital_staff" if u.get("authorized_hospital_id") else "patient"
        if not u.get("account_status"):
            patch["account_status"] = "active"
        if "route_history_consent" not in u:
            patch["route_history_consent"] = False
        if not u.get("created_at"):
            patch["created_at"] = now
        if not u.get("updated_at"):
            patch["updated_at"] = now
        if patch:
            db.users.update_one({"_id": u["_id"]}, {"$set": patch})
            counts["users_updated"] += 1

    for h in db.hospitals.find({}):
        hid = h["hospital_id"]
        patch = {}
        if "version" not in h:
            patch["version"] = 1
        if not h.get("verification_status"):
            patch["verification_status"] = "verified"
        if not h.get("operating_status"):
            patch["operating_status"] = "operational"
        if "contact_info" not in h:
            patch["contact_info"] = {"phone": "+91-20-00000000", "email": f"info@{hid.lower()}.example.com"}
        if not h.get("created_at"):
            patch["created_at"] = h.get("last_updated") or now
        if not h.get("updated_at"):
            patch["updated_at"] = h.get("last_updated") or now
        if patch:
            db.hospitals.update_one({"_id": h["_id"]}, {"$set": patch})
            counts["hospitals_updated"] += 1

        for dept_name in h.get("departments") or []:
            did = slug_dept_id(hid, dept_name)
            if not db.departments.find_one({"hospital_id": hid, "department_name": dept_name}):
                db.departments.insert_one({
                    "department_id": did,
                    "hospital_id": hid,
                    "department_name": dept_name,
                    "available_services": DEFAULT_DEPT_SERVICES.get(dept_name, [f"{dept_name} Consultation"]),
                    "department_status": "active",
                    "is_simulated": bool(h.get("is_simulated", True)),
                    "created_at": now,
                    "updated_at": now,
                })
                counts["departments_created"] += 1

        # General & Emergency bed inventory rows
        for bed_type, tot_key, occ_key in (
            ("general", "total_general_beds", "occupied_general_beds"),
            ("emergency", "total_emergency_beds", "occupied_emergency_beds"),
        ):
            inv_id = f"{hid}-INV-{bed_type.upper()}"
            if not db.bed_inventory.find_one({"hospital_id": hid, "department_id": None, "bed_type": bed_type}):
                tot = int(h.get(tot_key, 0))
                occ = int(h.get(occ_key, 0))
                db.bed_inventory.insert_one({
                    "inventory_id": inv_id,
                    "hospital_id": hid,
                    "department_id": None,
                    "bed_type": bed_type,
                    "total_beds": tot,
                    "occupied_beds": occ,
                    "available_beds": max(tot - occ, 0),
                    "last_updated": h.get("last_updated") or now,
                    "version": int(h.get("version", 1)),
                })
                counts["bed_inventory_created"] += 1

        if not db.hospital_status.find_one({"hospital_id": hid}):
            derived = derive({
                "staffed_patient_capacity": h.get("staffed_patient_capacity", 0),
                "current_emergency_patients": h.get("current_emergency_patients", 0),
                "total_general_beds": h.get("total_general_beds", 0),
                "occupied_general_beds": h.get("occupied_general_beds", 0),
                "total_emergency_beds": h.get("total_emergency_beds", 0),
                "occupied_emergency_beds": h.get("occupied_emergency_beds", 0),
            })
            db.hospital_status.insert_one({
                "hospital_id": hid,
                "staffed_patient_capacity": h.get("staffed_patient_capacity", 0),
                "current_emergency_patients": h.get("current_emergency_patients", 0),
                "emergency_available": bool(h.get("emergency_available", True)),
                "crowd_index": derived["crowd_index"],
                "crowd_level": derived["crowd_level"],
                "operating_status": h.get("operating_status", "operational"),
                "last_updated": h.get("last_updated") or now,
                "version": int(h.get("version", 1)),
            })
            counts["hospital_status_created"] += 1

    for entry in db.status_history.find({}):
        patch = {}
        if "changed_by" not in entry and "updated_by" in entry:
            patch["changed_by"] = entry["updated_by"]
        if "previous_values" not in entry and "previous_status" in entry:
            patch["previous_values"] = entry["previous_status"]
        if "updated_values" not in entry and "updated_status" in entry:
            patch["updated_values"] = entry["updated_status"]
        if "timestamp" not in entry and "updated_at" in entry:
            patch["timestamp"] = entry["updated_at"]
        if "change_reason" not in entry:
            patch["change_reason"] = "Status update"
        if patch:
            db.status_history.update_one({"_id": entry["_id"]}, {"$set": patch})
            counts["history_normalized"] += 1

    if not db.system_settings.find_one({"key": "global"}):
        db.system_settings.insert_one({
            "key": "global",
            "stale_after_minutes": 30,
            "default_radius_km": 25.0,
            "route_history_retention_days": 30,
            "emergency_number": "112",
            "updated_at": now,
        })

    return counts
