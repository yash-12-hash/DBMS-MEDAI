"""Hospital staff workspace endpoints: profile, departments, bed inventory, history, and team."""
import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pymongo.errors import DuplicateKeyError

from auth import require_staff
from database import get_db, run_with_transaction_or_fallback
from migrations import slug_dept_id
from models import (
    BedInventoryUpdateRequest,
    DepartmentCreateRequest,
    DepartmentUpdateRequest,
    HospitalProfileUpdateRequest,
    derive,
    iso,
    serialize_hospital,
)
from websocket_manager import manager

router = APIRouter(prefix="/api/staff", tags=["hospital_staff"])


def _verify_staff_hospital(user: dict, hospital_id: str) -> None:
    if user.get("authorized_hospital_id") != hospital_id:
        raise HTTPException(403, "You are not authorized to manage this hospital.")


def _sync_hospital_dept_list(db, hospital_id: str, session=None) -> list:
    depts = list(
        db.departments.find({"hospital_id": hospital_id, "department_status": {"$ne": "closed"}}, {"department_name": 1}, session=session)
    )
    names = [d["department_name"] for d in depts]
    db.hospitals.update_one({"hospital_id": hospital_id}, {"$set": {"departments": names}}, session=session)
    return names


@router.patch("/hospitals/{hospital_id}/profile")
async def update_hospital_profile(
    body: HospitalProfileUpdateRequest,
    hospital_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,32}$"),
    user: dict = Depends(require_staff),
):
    _verify_staff_hospital(user, hospital_id)
    db = get_db()
    doc = db.hospitals.find_one({"hospital_id": hospital_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Hospital not found.")

    cur_ver = int(doc.get("version", 1))
    if body.expected_version is not None and body.expected_version != cur_ver:
        raise HTTPException(409, f"Version mismatch (expected {body.expected_version}, current {cur_ver}). Refresh and retry.")

    patch = body.model_dump(exclude_none=True, exclude={"expected_version"})
    contact = dict(doc.get("contact_info") or {})
    if "phone" in patch:
        contact["phone"] = patch.pop("phone").strip()
    if "email" in patch:
        contact["email"] = patch.pop("email").strip()
    patch["contact_info"] = contact
    now = datetime.now(timezone.utc)
    next_ver = cur_ver + 1
    patch["updated_at"] = now
    patch["version"] = next_ver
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
            raise HTTPException(409, "Concurrent profile modification detected.")
        tracker["hosp"] = True
        if "operating_status" in patch and prev_hs is not None:
            db.hospital_status.update_one(
                {"hospital_id": hospital_id},
                {"$set": {"operating_status": patch["operating_status"], "version": next_ver}},
                session=session,
            )
            tracker["hs"] = True
        db.status_history.insert_one(
            {
                "history_id": history_id,
                "hospital_id": hospital_id,
                "changed_by": user["user_id"],
                "updated_by": user["user_id"],
                "previous_values": {k: doc.get(k) for k in ("hospital_name", "address", "facility_type", "operating_status", "contact_info")},
                "updated_values": {k: updated.get(k) for k in ("hospital_name", "address", "facility_type", "operating_status", "contact_info")},
                "timestamp": now,
                "updated_at": now,
                "change_reason": "Hospital profile update",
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
    serialized = serialize_hospital(updated, now)
    await manager.broadcast({"type": "hospital_update", "hospital": serialized, "server_time": iso(now)})
    return {"hospital": serialized}


@router.get("/hospitals/{hospital_id}/departments")
def list_hospital_departments(
    hospital_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,32}$"),
    user: dict = Depends(require_staff),
):
    _verify_staff_hospital(user, hospital_id)
    db = get_db()
    depts = list(db.departments.find({"hospital_id": hospital_id}, {"_id": 0}).sort("department_name", 1))
    invs = {
        inv["department_id"]: inv
        for inv in db.bed_inventory.find({"hospital_id": hospital_id, "department_id": {"$ne": None}}, {"_id": 0})
    }
    for d in depts:
        d["created_at"] = iso(d.get("created_at"))
        d["updated_at"] = iso(d.get("updated_at"))
        inv = invs.get(d["department_id"])
        if inv:
            inv["last_updated"] = iso(inv.get("last_updated"))
        d["bed_inventory"] = inv
    return {"departments": depts, "count": len(depts)}


@router.post("/hospitals/{hospital_id}/departments", status_code=201)
async def create_department(
    body: DepartmentCreateRequest,
    hospital_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,32}$"),
    user: dict = Depends(require_staff),
):
    _verify_staff_hospital(user, hospital_id)
    if body.occupied_beds > body.total_beds:
        raise HTTPException(422, "Occupied beds cannot exceed total beds.")
    db = get_db()
    hosp = db.hospitals.find_one({"hospital_id": hospital_id}, {"_id": 0})
    if not hosp:
        raise HTTPException(404, "Hospital not found.")

    dept_name = body.department_name.strip()
    dept_id = slug_dept_id(hospital_id, dept_name)
    now = datetime.now(timezone.utc)
    if db.departments.find_one({"hospital_id": hospital_id, "department_name": {"$regex": f"^{re.escape(dept_name)}$", "$options": "i"}}):
        raise HTTPException(409, f"Department '{dept_name}' already exists for this hospital.")

    dept_doc = {
        "department_id": dept_id,
        "hospital_id": hospital_id,
        "department_name": dept_name,
        "available_services": [s.strip() for s in body.available_services if s.strip()],
        "department_status": body.department_status,
        "is_simulated": bool(hosp.get("is_simulated", True)),
        "created_at": now,
        "updated_at": now,
    }
    inv_doc = {
        "inventory_id": f"{dept_id}-INV",
        "hospital_id": hospital_id,
        "department_id": dept_id,
        "bed_type": "department",
        "total_beds": body.total_beds,
        "occupied_beds": body.occupied_beds,
        "available_beds": body.total_beds - body.occupied_beds,
        "last_updated": now,
        "version": 1,
    }
    prev_depts_list = list(hosp.get("departments") or [])
    history_id = f"HST-{uuid.uuid4().hex[:12].upper()}"
    tracker = {"dept": False, "inv": False, "synced": False, "history": False}

    def _write(session):
        try:
            db.departments.insert_one({**dept_doc}, session=session)
            tracker["dept"] = True
            db.bed_inventory.insert_one({**inv_doc}, session=session)
            tracker["inv"] = True
        except DuplicateKeyError as exc:
            raise HTTPException(409, f"Department '{dept_name}' already exists.") from exc
        _sync_hospital_dept_list(db, hospital_id, session=session)
        tracker["synced"] = True
        db.status_history.insert_one(
            {
                "history_id": history_id,
                "hospital_id": hospital_id,
                "changed_by": user["user_id"],
                "updated_by": user["user_id"],
                "previous_values": {},
                "updated_values": {"department_added": dept_name, "department_status": body.department_status},
                "timestamp": now,
                "updated_at": now,
                "change_reason": f"Added department {dept_name}",
            },
            session=session,
        )
        tracker["history"] = True

    def _rollback():
        if tracker["history"]:
            db.status_history.delete_one({"history_id": history_id})
        if tracker["synced"]:
            db.hospitals.update_one({"hospital_id": hospital_id}, {"$set": {"departments": prev_depts_list}})
        if tracker["inv"]:
            db.bed_inventory.delete_one({"inventory_id": inv_doc["inventory_id"]})
        if tracker["dept"]:
            db.departments.delete_one({"department_id": dept_id})

    run_with_transaction_or_fallback(db, _write, rollback_fn=_rollback)

    updated_hosp = db.hospitals.find_one({"hospital_id": hospital_id}, {"_id": 0})
    await manager.broadcast({"type": "hospital_update", "hospital": serialize_hospital(updated_hosp), "server_time": iso(now)})
    dept_doc["created_at"] = iso(now)
    dept_doc["updated_at"] = iso(now)
    inv_doc["last_updated"] = iso(now)
    dept_doc["bed_inventory"] = inv_doc
    return {"department": dept_doc}


@router.patch("/hospitals/{hospital_id}/departments/{department_id}")
async def update_department(
    body: DepartmentUpdateRequest,
    hospital_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,32}$"),
    department_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,48}$"),
    user: dict = Depends(require_staff),
):
    _verify_staff_hospital(user, hospital_id)
    db = get_db()
    dept = db.departments.find_one({"hospital_id": hospital_id, "department_id": department_id}, {"_id": 0})
    if not dept:
        raise HTTPException(404, "Department not found.")
    hosp = db.hospitals.find_one({"hospital_id": hospital_id}, {"_id": 0, "departments": 1})
    prev_depts_list = list((hosp or {}).get("departments") or [])

    patch = body.model_dump(exclude_none=True)
    if "department_name" in patch:
        patch["department_name"] = patch["department_name"].strip()
    if "available_services" in patch:
        patch["available_services"] = [s.strip() for s in patch["available_services"] if s.strip()]
    now = datetime.now(timezone.utc)
    patch["updated_at"] = now

    history_id = f"HST-{uuid.uuid4().hex[:12].upper()}"
    tracker = {"dept": False, "synced": False, "history": False}

    def _write(session):
        db.departments.update_one({"hospital_id": hospital_id, "department_id": department_id}, {"$set": patch}, session=session)
        tracker["dept"] = True
        _sync_hospital_dept_list(db, hospital_id, session=session)
        tracker["synced"] = True
        db.status_history.insert_one(
            {
                "history_id": history_id,
                "hospital_id": hospital_id,
                "changed_by": user["user_id"],
                "updated_by": user["user_id"],
                "previous_values": {"department_status": dept.get("department_status"), "department_name": dept.get("department_name")},
                "updated_values": {k: patch[k] for k in patch if k != "updated_at"},
                "timestamp": now,
                "updated_at": now,
                "change_reason": f"Updated department {dept['department_name']}",
            },
            session=session,
        )
        tracker["history"] = True

    def _rollback():
        if tracker["history"]:
            db.status_history.delete_one({"history_id": history_id})
        if tracker["synced"]:
            db.hospitals.update_one({"hospital_id": hospital_id}, {"$set": {"departments": prev_depts_list}})
        if tracker["dept"]:
            db.departments.replace_one({"department_id": department_id, "updated_at": now}, dept)

    run_with_transaction_or_fallback(db, _write, rollback_fn=_rollback)
    updated_hosp = db.hospitals.find_one({"hospital_id": hospital_id}, {"_id": 0})
    await manager.broadcast({"type": "hospital_update", "hospital": serialize_hospital(updated_hosp), "server_time": iso(now)})
    updated_dept = db.departments.find_one({"hospital_id": hospital_id, "department_id": department_id}, {"_id": 0})
    updated_dept["created_at"] = iso(updated_dept.get("created_at"))
    updated_dept["updated_at"] = iso(updated_dept.get("updated_at"))
    return {"department": updated_dept}


@router.get("/hospitals/{hospital_id}/beds")
def list_bed_inventory(
    hospital_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,32}$"),
    user: dict = Depends(require_staff),
):
    _verify_staff_hospital(user, hospital_id)
    db = get_db()
    rows = list(db.bed_inventory.find({"hospital_id": hospital_id}, {"_id": 0}).sort("inventory_id", 1))
    depts = {d["department_id"]: d["department_name"] for d in db.departments.find({"hospital_id": hospital_id}, {"department_id": 1, "department_name": 1})}
    for r in rows:
        r["department_name"] = depts.get(r.get("department_id"))
        r["last_updated"] = iso(r.get("last_updated"))
    return {"bed_inventory": rows, "count": len(rows)}


@router.patch("/hospitals/{hospital_id}/beds/{inventory_id}")
async def update_bed_inventory(
    body: BedInventoryUpdateRequest,
    hospital_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,32}$"),
    inventory_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,64}$"),
    user: dict = Depends(require_staff),
):
    _verify_staff_hospital(user, hospital_id)
    db = get_db()
    inv = db.bed_inventory.find_one({"hospital_id": hospital_id, "inventory_id": inventory_id}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Bed inventory record not found.")

    cur_ver = int(inv.get("version", 1))
    if body.expected_version is not None and body.expected_version != cur_ver:
        raise HTTPException(409, f"Bed inventory was modified concurrently (expected v{body.expected_version}, current v{cur_ver}).")

    new_total = body.total_beds if body.total_beds is not None else int(inv["total_beds"])
    new_occ = body.occupied_beds if body.occupied_beds is not None else int(inv["occupied_beds"])
    if new_occ > new_total:
        raise HTTPException(422, "Occupied beds cannot exceed total beds.")
    new_avail = new_total - new_occ
    now = datetime.now(timezone.utc)
    next_ver = cur_ver + 1
    prev_hosp = db.hospitals.find_one({"hospital_id": hospital_id}, {"_id": 0})
    prev_hs = db.hospital_status.find_one({"hospital_id": hospital_id}, {"_id": 0})
    history_id = f"HST-{uuid.uuid4().hex[:12].upper()}"
    next_hosp_ver = int(prev_hosp.get("version", 1)) + 1 if prev_hosp else None
    tracker = {"inv": False, "hosp": False, "hs": False, "history": False}

    def _write(session):
        updated_inv = db.bed_inventory.find_one_and_update(
            {"hospital_id": hospital_id, "inventory_id": inventory_id, "version": cur_ver},
            {
                "$set": {
                    "total_beds": new_total,
                    "occupied_beds": new_occ,
                    "available_beds": new_avail,
                    "last_updated": now,
                    "version": next_ver,
                }
            },
            return_document=True,
            session=session,
        )
        if not updated_inv:
            raise HTTPException(409, "Concurrent bed inventory update detected. Refresh and retry.")
        tracker["inv"] = True

        hosp = db.hospitals.find_one({"hospital_id": hospital_id}, {"_id": 0}, session=session)
        if inv.get("bed_type") in ("general", "emergency") and inv.get("department_id") is None and hosp:
            tot_k = "total_general_beds" if inv["bed_type"] == "general" else "total_emergency_beds"
            occ_k = "occupied_general_beds" if inv["bed_type"] == "general" else "occupied_emergency_beds"
            merged = {
                "staffed_patient_capacity": hosp["staffed_patient_capacity"],
                "current_emergency_patients": hosp["current_emergency_patients"],
                "total_general_beds": hosp["total_general_beds"],
                "occupied_general_beds": hosp["occupied_general_beds"],
                "total_emergency_beds": hosp["total_emergency_beds"],
                "occupied_emergency_beds": hosp["occupied_emergency_beds"],
                tot_k: new_total,
                occ_k: new_occ,
            }
            derived = derive(merged)
            db.hospitals.update_one(
                {"hospital_id": hospital_id},
                {
                    "$set": {
                        tot_k: new_total,
                        occ_k: new_occ,
                        **derived,
                        "last_updated": now,
                        "updated_at": now,
                        "version": next_hosp_ver,
                    }
                },
                session=session,
            )
            tracker["hosp"] = True
            if prev_hs is not None:
                db.hospital_status.update_one(
                    {"hospital_id": hospital_id},
                    {"$set": {"last_updated": now, "version": next_hosp_ver}},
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
                    "inventory_id": inventory_id,
                    "total_beds": inv["total_beds"],
                    "occupied_beds": inv["occupied_beds"],
                    "available_beds": inv["available_beds"],
                },
                "updated_values": {
                    "inventory_id": inventory_id,
                    "total_beds": new_total,
                    "occupied_beds": new_occ,
                    "available_beds": new_avail,
                },
                "timestamp": now,
                "updated_at": now,
                "change_reason": body.change_reason or f"Updated {inv['bed_type']} bed inventory",
            },
            session=session,
        )
        tracker["history"] = True
        return updated_inv

    def _rollback():
        if tracker["history"]:
            db.status_history.delete_one({"history_id": history_id})
        if tracker["hs"] and prev_hs is not None and next_hosp_ver is not None:
            db.hospital_status.replace_one({"hospital_id": hospital_id, "version": next_hosp_ver}, prev_hs)
        if tracker["hosp"] and prev_hosp is not None and next_hosp_ver is not None:
            db.hospitals.replace_one({"hospital_id": hospital_id, "version": next_hosp_ver}, prev_hosp)
        if tracker["inv"]:
            db.bed_inventory.replace_one({"inventory_id": inventory_id, "version": next_ver}, inv)

    _mode, updated_inv = run_with_transaction_or_fallback(db, _write, rollback_fn=_rollback)
    updated_hosp = db.hospitals.find_one({"hospital_id": hospital_id}, {"_id": 0})
    await manager.broadcast({"type": "hospital_update", "hospital": serialize_hospital(updated_hosp), "server_time": iso(now)})
    updated_inv.pop("_id", None)
    updated_inv["last_updated"] = iso(updated_inv.get("last_updated"))
    return {"bed_inventory": updated_inv}


@router.get("/hospitals/{hospital_id}/status-history")
def get_hospital_status_history(
    hospital_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,32}$"),
    limit: int = Query(50, ge=1, le=200),
    user: dict = Depends(require_staff),
):
    _verify_staff_hospital(user, hospital_id)
    db = get_db()
    rows = list(db.status_history.find({"hospital_id": hospital_id}, {"_id": 0}).sort("updated_at", -1).limit(limit))
    uid_list = list({r.get("changed_by") or r.get("updated_by") for r in rows if r.get("changed_by") or r.get("updated_by")})
    users = {u["user_id"]: u["name"] for u in db.users.find({"user_id": {"$in": uid_list}}, {"user_id": 1, "name": 1})}
    for r in rows:
        uid = r.get("changed_by") or r.get("updated_by")
        r["changed_by_name"] = users.get(uid, uid)
        r["timestamp"] = iso(r.get("timestamp") or r.get("updated_at"))
        r["updated_at"] = r["timestamp"]
    return {"history": rows, "count": len(rows)}


@router.get("/hospitals/{hospital_id}/team")
def list_hospital_staff_team(
    hospital_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,32}$"),
    user: dict = Depends(require_staff),
):
    _verify_staff_hospital(user, hospital_id)
    rows = list(
        get_db()
        .users.find({"role": "hospital_staff", "authorized_hospital_id": hospital_id}, {"_id": 0, "password_hash": 0})
        .sort("name", 1)
    )
    for r in rows:
        r["created_at"] = iso(r.get("created_at"))
        r["updated_at"] = iso(r.get("updated_at"))
    return {"staff": rows, "count": len(rows)}
