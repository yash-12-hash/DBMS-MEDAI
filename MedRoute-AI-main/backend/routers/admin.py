"""Administrator workspace endpoints: hospital verification, user management, audit logs, and settings."""
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pymongo.errors import DuplicateKeyError

from auth import hash_password, require_admin, sanitize_user
from database import get_db, run_with_transaction_or_fallback
from migrations import DEFAULT_DEPT_SERVICES, slug_dept_id
from models import (
    AdminHospitalVerifyRequest,
    AdminSettingsUpdateRequest,
    AdminUserCreateRequest,
    AdminUserUpdateRequest,
    HospitalCreateRequest,
    derive,
    iso,
    serialize_hospital,
)
from websocket_manager import manager

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _parse_iso_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError as exc:
        raise HTTPException(422, f"Invalid ISO date format: {value}") from exc


@router.get("/hospitals")
def admin_list_hospitals(user: dict = Depends(require_admin)):
    docs = list(get_db().hospitals.find({}, {"_id": 0}).sort("hospital_id", 1))
    return {"hospitals": [serialize_hospital(d) for d in docs], "count": len(docs)}


@router.post("/hospitals", status_code=201)
async def admin_create_hospital(body: HospitalCreateRequest, user: dict = Depends(require_admin)):
    db = get_db()
    now = datetime.now(timezone.utc)
    hid = f"H{uuid.uuid4().hex[:6].upper()}"
    clean_depts = []
    seen_depts = set()
    for d in body.departments:
        name = d.strip()
        if name and name.lower() not in seen_depts:
            seen_depts.add(name.lower())
            clean_depts.append(name)

    status = {
        "staffed_patient_capacity": body.staffed_patient_capacity,
        "current_emergency_patients": 0,
        "total_general_beds": body.total_general_beds,
        "occupied_general_beds": 0,
        "total_emergency_beds": body.total_emergency_beds,
        "occupied_emergency_beds": 0,
        "emergency_available": body.emergency_available,
    }
    derived = derive(status)
    doc = {
        "hospital_id": hid,
        "hospital_name": body.hospital_name.strip(),
        "address": body.address.strip(),
        "facility_type": body.facility_type.strip(),
        "departments": clean_depts,
        "location": {"type": "Point", "coordinates": [body.lng, body.lat]},
        "contact_info": {"phone": body.phone or "", "email": body.email or ""},
        "verification_status": body.verification_status,
        "operating_status": body.operating_status,
        "version": 1,
        **status,
        **derived,
        "last_updated": now,
        "created_at": now,
        "updated_at": now,
        "is_simulated": body.is_simulated,
    }
    dept_docs = [
        {
            "department_id": slug_dept_id(hid, dept_name),
            "hospital_id": hid,
            "department_name": dept_name,
            "available_services": DEFAULT_DEPT_SERVICES.get(dept_name, [f"{dept_name} Consultation"]),
            "department_status": "active",
            "is_simulated": body.is_simulated,
            "created_at": now,
            "updated_at": now,
        }
        for dept_name in clean_depts
    ]
    bed_docs = [
        {
            "inventory_id": f"{hid}-INV-{bed_type.upper()}",
            "hospital_id": hid,
            "department_id": None,
            "bed_type": bed_type,
            "total_beds": total,
            "occupied_beds": 0,
            "available_beds": total,
            "last_updated": now,
            "version": 1,
        }
        for bed_type, total in (("general", body.total_general_beds), ("emergency", body.total_emergency_beds))
    ]
    status_doc = {
        "hospital_id": hid,
        "staffed_patient_capacity": body.staffed_patient_capacity,
        "current_emergency_patients": 0,
        "emergency_available": body.emergency_available,
        "crowd_index": derived["crowd_index"],
        "crowd_level": derived["crowd_level"],
        "operating_status": body.operating_status,
        "last_updated": now,
        "version": 1,
    }
    hist_doc = {
        "history_id": f"HST-{uuid.uuid4().hex[:12].upper()}",
        "hospital_id": hid,
        "changed_by": user["user_id"],
        "updated_by": user["user_id"],
        "previous_values": {},
        "updated_values": {
            "verification_status": body.verification_status,
            "operating_status": body.operating_status,
            "total_general_beds": body.total_general_beds,
            "total_emergency_beds": body.total_emergency_beds,
        },
        "timestamp": now,
        "updated_at": now,
        "change_reason": "Hospital registered by administrator",
        "is_simulated": body.is_simulated,
    }
    created = {"hospital": False, "departments": False, "beds": False, "status": False, "history": False}

    def _write(session):
        db.hospitals.insert_one({**doc}, session=session)
        created["hospital"] = True
        if dept_docs:
            db.departments.insert_many([{**d} for d in dept_docs], session=session)
            created["departments"] = True
        db.bed_inventory.insert_many([{**b} for b in bed_docs], session=session)
        created["beds"] = True
        db.hospital_status.insert_one({**status_doc}, session=session)
        created["status"] = True
        db.status_history.insert_one({**hist_doc}, session=session)
        created["history"] = True

    def _rollback():
        if created["history"]:
            db.status_history.delete_one({"history_id": hist_doc["history_id"]})
        if created["status"]:
            db.hospital_status.delete_one({"hospital_id": hid})
        if created["beds"]:
            db.bed_inventory.delete_many({"hospital_id": hid})
        if created["departments"]:
            db.departments.delete_many({"hospital_id": hid})
        if created["hospital"]:
            db.hospitals.delete_one({"hospital_id": hid})

    run_with_transaction_or_fallback(db, _write, rollback_fn=_rollback)
    serialized = serialize_hospital(doc, now)
    await manager.broadcast({"type": "hospital_update", "hospital": serialized, "server_time": iso(now)})
    return {"hospital": serialized}


@router.patch("/hospitals/{hospital_id}/verify")
async def admin_verify_hospital(
    body: AdminHospitalVerifyRequest,
    hospital_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,32}$"),
    user: dict = Depends(require_admin),
):
    db = get_db()
    doc = db.hospitals.find_one({"hospital_id": hospital_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Hospital not found.")

    cur_ver = int(doc.get("version", 1))
    if body.expected_version is not None and body.expected_version != cur_ver:
        raise HTTPException(
            409,
            f"Hospital version mismatch (expected {body.expected_version}, current {cur_ver}). Refresh and retry.",
        )

    now = datetime.now(timezone.utc)
    next_ver = cur_ver + 1
    next_op_status = body.operating_status or doc.get("operating_status", "operational")
    patch = {
        "verification_status": body.verification_status,
        "operating_status": next_op_status,
        "updated_at": now,
        "version": next_ver,
    }
    prev_hs = db.hospital_status.find_one({"hospital_id": hospital_id}, {"_id": 0})
    history_id = f"HST-{uuid.uuid4().hex[:12].upper()}"
    tracker = {"hosp": False, "hs": False, "history": False}

    def _write(session):
        updated = db.hospitals.find_one_and_update(
            {"hospital_id": hospital_id, "version": cur_ver},
            {"$set": patch},
            return_document=True,
            session=session,
        )
        if not updated:
            raise HTTPException(409, "Concurrent modification detected while verifying hospital.")
        tracker["hosp"] = True

        if prev_hs is not None:
            db.hospital_status.update_one(
                {"hospital_id": hospital_id},
                {"$set": {"operating_status": next_op_status, "version": next_ver}},
                session=session,
            )
            tracker["hs"] = True
        db.status_history.insert_one(
            {
                "history_id": history_id,
                "hospital_id": hospital_id,
                "changed_by": user["user_id"],
                "updated_by": user["user_id"],
                "previous_values": {
                    "verification_status": doc.get("verification_status"),
                    "operating_status": doc.get("operating_status"),
                },
                "updated_values": {
                    "verification_status": body.verification_status,
                    "operating_status": next_op_status,
                },
                "timestamp": now,
                "updated_at": now,
                "change_reason": body.reason or "Administrator verification update",
            },
            session=session,
        )
        tracker["history"] = True
        return updated

    def _rollback():
        if tracker["history"]:
            db.status_history.delete_one({"history_id": history_id})
        if tracker["hs"] and prev_hs is not None:
            db.hospital_status.replace_one({"hospital_id": hospital_id, "version": next_ver}, prev_hs)
        if tracker["hosp"]:
            db.hospitals.replace_one({"hospital_id": hospital_id, "version": next_ver}, doc)

    _mode, updated = run_with_transaction_or_fallback(db, _write, rollback_fn=_rollback)
    serialized = serialize_hospital(updated)
    await manager.broadcast({"type": "hospital_update", "hospital": serialized, "server_time": iso(now)})
    return {"hospital": serialized}


@router.get("/users")
def admin_list_users(
    role: Optional[str] = Query(None),
    account_status: Optional[str] = Query(None),
    user: dict = Depends(require_admin),
):
    q: dict = {}
    if role and role != "all":
        q["role"] = role
    if account_status and account_status != "all":
        q["account_status"] = account_status
    rows = list(get_db().users.find(q, {"_id": 0, "password_hash": 0}).sort("created_at", -1))
    return {"users": [sanitize_user(u) for u in rows], "count": len(rows)}


@router.post("/users", status_code=201)
def admin_create_user(body: AdminUserCreateRequest, user: dict = Depends(require_admin)):
    db = get_db()
    email = body.email.strip().lower()
    if db.users.find_one({"email": email}):
        raise HTTPException(409, "An account with this email already exists.")
    if body.role == "hospital_staff":
        if not body.authorized_hospital_id:
            raise HTTPException(422, "Hospital staff accounts must specify authorized_hospital_id.")
        if not db.hospitals.find_one({"hospital_id": body.authorized_hospital_id}, {"_id": 1}):
            raise HTTPException(404, "Assigned hospital not found.")
    now = datetime.now(timezone.utc)
    new_user = {
        "user_id": f"U-{uuid.uuid4().hex[:8].upper()}",
        "name": body.name.strip(),
        "email": email,
        "password_hash": hash_password(body.password),
        "role": body.role,
        "authorized_hospital_id": body.authorized_hospital_id if body.role == "hospital_staff" else None,
        "phone": body.phone.strip() if body.phone else None,
        "account_status": "active",
        "route_history_consent": False,
        "created_at": now,
        "updated_at": now,
    }
    try:
        db.users.insert_one({**new_user})
    except DuplicateKeyError as exc:
        raise HTTPException(409, "Email already exists.") from exc
    return {"user": sanitize_user(new_user)}


@router.patch("/users/{user_id}")
def admin_update_user(
    user_id: str,
    body: AdminUserUpdateRequest,
    admin: dict = Depends(require_admin),
):
    db = get_db()
    target = db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    if not target:
        raise HTTPException(404, "User not found.")
    if user_id == admin["user_id"] and body.account_status == "suspended":
        raise HTTPException(422, "Administrators cannot suspend their own active account.")

    patch = body.model_dump(exclude_none=True)
    if patch.get("authorized_hospital_id"):
        if not db.hospitals.find_one({"hospital_id": patch["authorized_hospital_id"]}, {"_id": 1}):
            raise HTTPException(404, "Assigned hospital not found.")
    if patch:
        patch["updated_at"] = datetime.now(timezone.utc)
        db.users.update_one({"user_id": user_id}, {"$set": patch})
    updated = db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    return {"user": sanitize_user(updated)}


@router.get("/audit-logs")
def admin_audit_logs(
    hospital_id: Optional[str] = Query(None, max_length=32),
    changed_by: Optional[str] = Query(None, max_length=40),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    skip: int = Query(0, ge=0),
    user: dict = Depends(require_admin),
):
    db = get_db()
    q: dict = {}
    if hospital_id:
        q["hospital_id"] = hospital_id
    if changed_by:
        q["$or"] = [{"changed_by": changed_by}, {"updated_by": changed_by}]
    s_dt = _parse_iso_dt(start_date)
    e_dt = _parse_iso_dt(end_date)
    if s_dt or e_dt:
        t_q = {}
        if s_dt:
            t_q["$gte"] = s_dt
        if e_dt:
            t_q["$lte"] = e_dt
        q["updated_at"] = t_q

    total = db.status_history.count_documents(q)
    rows = list(db.status_history.find(q, {"_id": 0}).sort("updated_at", -1).skip(skip).limit(limit))
    hids = list({r["hospital_id"] for r in rows})
    uids = list({r.get("changed_by") or r.get("updated_by") for r in rows if r.get("changed_by") or r.get("updated_by")})
    hosp_map = {h["hospital_id"]: h["hospital_name"] for h in db.hospitals.find({"hospital_id": {"$in": hids}}, {"hospital_id": 1, "hospital_name": 1})}
    user_map = {u["user_id"]: {"name": u["name"], "role": u.get("role")} for u in db.users.find({"user_id": {"$in": uids}}, {"user_id": 1, "name": 1, "role": 1})}

    for r in rows:
        uid = r.get("changed_by") or r.get("updated_by")
        r["hospital_name"] = hosp_map.get(r["hospital_id"], r["hospital_id"])
        r["changed_by_name"] = (user_map.get(uid) or {}).get("name", uid)
        r["changed_by_role"] = (user_map.get(uid) or {}).get("role")
        r["timestamp"] = iso(r.get("timestamp") or r.get("updated_at"))
        r["updated_at"] = r["timestamp"]
    return {"logs": rows, "total": total, "limit": limit, "skip": skip}


@router.get("/settings")
def admin_get_settings(user: dict = Depends(require_admin)):
    doc = get_db().system_settings.find_one({"key": "global"}, {"_id": 0}) or {
        "key": "global",
        "stale_after_minutes": 30,
        "default_radius_km": 25.0,
        "route_history_retention_days": 30,
        "emergency_number": "112",
    }
    doc["updated_at"] = iso(doc.get("updated_at"))
    return {"settings": doc}


@router.patch("/settings")
def admin_update_settings(body: AdminSettingsUpdateRequest, user: dict = Depends(require_admin)):
    patch = body.model_dump(exclude_none=True)
    patch["updated_at"] = datetime.now(timezone.utc)
    patch["updated_by"] = user["user_id"]
    get_db().system_settings.update_one({"key": "global"}, {"$set": patch}, upsert=True)
    doc = get_db().system_settings.find_one({"key": "global"}, {"_id": 0})
    doc["updated_at"] = iso(doc.get("updated_at"))
    return {"settings": doc}
