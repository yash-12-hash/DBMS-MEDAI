"""Patient workspace endpoints: saved hospitals, route history, visit requests, and notifications."""
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pymongo.errors import DuplicateKeyError

from auth import current_user, require_patient
from database import get_db
from models import (
    VALID_VISIT_TRANSITIONS,
    SavedHospitalRequest,
    VisitCreateRequest,
    VisitStatusUpdateRequest,
    iso,
    serialize_hospital,
)
from websocket_manager import manager

router = APIRouter(prefix="/api", tags=["patient"])

VISIT_DISCLAIMER = (
    "A visit request alerts the hospital desk of your intended arrival; "
    "it is NOT a confirmed medical appointment or guaranteed admission."
)


async def create_and_push_notification(
    recipient_id: str,
    title: str,
    message: str,
    kind: str = "info",
    related_id: Optional[str] = None,
) -> dict:
    now = datetime.now(timezone.utc)
    doc = {
        "notification_id": f"NTF-{uuid.uuid4().hex[:10].upper()}",
        "recipient_id": recipient_id,
        "title": title,
        "message": message,
        "kind": kind,
        "related_id": related_id,
        "read": False,
        "created_at": now,
    }
    get_db().notifications.insert_one({**doc})
    payload = {**doc, "created_at": iso(now)}
    await manager.send_to_user(recipient_id, {"type": "notification", "event_id": doc["notification_id"], "notification": payload})
    return payload


# ---------- Saved Hospitals ----------
@router.get("/patient/saved-hospitals")
def list_saved_hospitals(user: dict = Depends(require_patient)):
    db = get_db()
    saved = list(db.saved_hospitals.find({"patient_id": user["user_id"]}, {"_id": 0}).sort("created_at", -1))
    hids = [s["hospital_id"] for s in saved]
    hosp_map = {}
    if hids:
        for h in db.hospitals.find({"hospital_id": {"$in": hids}}, {"_id": 0}):
            hosp_map[h["hospital_id"]] = serialize_hospital(h)
    items = []
    for s in saved:
        items.append({
            "hospital_id": s["hospital_id"],
            "label": s.get("label"),
            "created_at": iso(s.get("created_at")),
            "hospital": hosp_map.get(s["hospital_id"]),
        })
    return {"saved_hospitals": items, "count": len(items)}


@router.post("/patient/saved-hospitals", status_code=201)
def save_hospital(body: SavedHospitalRequest, user: dict = Depends(require_patient)):
    db = get_db()
    hosp = db.hospitals.find_one({"hospital_id": body.hospital_id}, {"_id": 0, "hospital_id": 1})
    if not hosp:
        raise HTTPException(404, "Hospital not found.")
    now = datetime.now(timezone.utc)
    doc = {
        "patient_id": user["user_id"],
        "hospital_id": body.hospital_id,
        "label": body.label.strip() if body.label else None,
        "created_at": now,
    }
    try:
        if db.saved_hospitals.find_one({"patient_id": user["user_id"], "hospital_id": body.hospital_id}):
            db.saved_hospitals.update_one(
                {"patient_id": user["user_id"], "hospital_id": body.hospital_id},
                {"$set": {"label": doc["label"]}},
            )
        else:
            db.saved_hospitals.insert_one(doc)
    except DuplicateKeyError:
        pass
    return {"saved": {"hospital_id": body.hospital_id, "label": doc["label"], "created_at": iso(now)}}


@router.delete("/patient/saved-hospitals/{hospital_id}")
def remove_saved_hospital(
    hospital_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,32}$"),
    user: dict = Depends(require_patient),
):
    res = get_db().saved_hospitals.delete_one({"patient_id": user["user_id"], "hospital_id": hospital_id})
    if res.deleted_count == 0:
        raise HTTPException(404, "Saved hospital entry not found.")
    return {"detail": "Removed from saved hospitals."}


# ---------- Route History ----------
@router.get("/patient/route-history")
def list_route_history(
    limit: int = Query(30, ge=1, le=100),
    user: dict = Depends(require_patient),
):
    rows = list(
        get_db()
        .route_history.find({"user_id": user["user_id"]}, {"_id": 0, "expires_at": 0})
        .sort("created_at", -1)
        .limit(limit)
    )
    for r in rows:
        r["created_at"] = iso(r.get("created_at"))
    return {"route_history": rows, "count": len(rows), "consent_enabled": bool(user.get("route_history_consent"))}


@router.delete("/patient/route-history")
def clear_route_history(user: dict = Depends(require_patient)):
    res = get_db().route_history.delete_many({"user_id": user["user_id"]})
    return {"deleted_count": res.deleted_count}


@router.delete("/patient/route-history/{route_id}")
def delete_route_history_item(route_id: str, user: dict = Depends(require_patient)):
    res = get_db().route_history.delete_one({"route_id": route_id, "user_id": user["user_id"]})
    if res.deleted_count == 0:
        raise HTTPException(404, "Route history entry not found.")
    return {"detail": "Route history entry deleted."}


# ---------- Visits ----------
@router.get("/visits")
def list_visits(
    status: Optional[str] = Query(None, max_length=20),
    limit: int = Query(50, ge=1, le=100),
    user: dict = Depends(current_user),
):
    db = get_db()
    role = user.get("role")
    query: dict = {}
    if role == "patient":
        query["patient_id"] = user["user_id"]
    elif role == "hospital_staff":
        query["hospital_id"] = user.get("authorized_hospital_id")
    elif role != "admin":
        raise HTTPException(403, "Unauthorized role.")

    if status and status != "all":
        query["visit_status"] = status

    rows = list(db.visits.find(query, {"_id": 0}).sort("created_at", -1).limit(limit))
    hids = list({r["hospital_id"] for r in rows})
    hosp_names = {
        h["hospital_id"]: h["hospital_name"]
        for h in db.hospitals.find({"hospital_id": {"$in": hids}}, {"hospital_id": 1, "hospital_name": 1})
    }
    for r in rows:
        r["hospital_name"] = hosp_names.get(r["hospital_id"], r["hospital_id"])
        r["created_at"] = iso(r.get("created_at"))
        r["updated_at"] = iso(r.get("updated_at"))
        if role == "patient":
            # Ensure patients never see internal metadata about other users
            r.pop("handled_by", None)
    return {"visits": rows, "count": len(rows), "disclaimer": VISIT_DISCLAIMER}


@router.post("/visits", status_code=201)
async def create_visit(body: VisitCreateRequest, user: dict = Depends(require_patient)):
    db = get_db()
    hosp = db.hospitals.find_one({"hospital_id": body.hospital_id}, {"_id": 0})
    if not hosp:
        raise HTTPException(404, "Hospital not found.")
    if hosp.get("operating_status") == "closed":
        raise HTTPException(422, "Cannot submit a visit request to a closed hospital.")

    dept_name = None
    if body.department_id:
        dept = db.departments.find_one({"department_id": body.department_id, "hospital_id": body.hospital_id}, {"_id": 0})
        if not dept:
            raise HTTPException(404, "Selected department not found at this hospital.")
        if dept.get("department_status") == "closed":
            raise HTTPException(422, "Selected department is currently closed.")
        dept_name = dept.get("department_name")

    now = datetime.now(timezone.utc)
    visit = {
        "visit_id": f"VST-{uuid.uuid4().hex[:10].upper()}",
        "patient_id": user["user_id"],
        "patient_name": user["name"],
        "hospital_id": body.hospital_id,
        "department_id": body.department_id,
        "department_name": dept_name,
        "need_type": body.need_type,
        "note": body.note.strip() if body.note else None,
        "visit_status": "requested",
        "staff_note": None,
        "created_at": now,
        "updated_at": now,
    }
    db.visits.insert_one({**visit})

    # Notify staff assigned to this hospital
    staff_users = list(
        db.users.find(
            {"role": "hospital_staff", "authorized_hospital_id": body.hospital_id, "account_status": "active"},
            {"user_id": 1},
        )
    )
    for st in staff_users:
        await create_and_push_notification(
            recipient_id=st["user_id"],
            title=f"New visit request ({body.need_type})",
            message=f"{user['name']} notified arrival intent for {hosp['hospital_name']}{f' ({dept_name})' if dept_name else ''}.",
            kind="visit_request",
            related_id=visit["visit_id"],
        )

    out = {
        **visit,
        "hospital_name": hosp["hospital_name"],
        "created_at": iso(now),
        "updated_at": iso(now),
    }
    return {"visit": out, "disclaimer": VISIT_DISCLAIMER}


@router.patch("/visits/{visit_id}")
async def update_visit_status(
    visit_id: str,
    body: VisitStatusUpdateRequest,
    user: dict = Depends(current_user),
):
    db = get_db()
    visit = db.visits.find_one({"visit_id": visit_id}, {"_id": 0})
    if not visit:
        raise HTTPException(404, "Visit request not found.")

    role = user.get("role")
    if role == "patient":
        if visit["patient_id"] != user["user_id"]:
            raise HTTPException(403, "You can only manage your own visit requests.")
        if body.visit_status != "cancelled":
            raise HTTPException(403, "Patients may only cancel their own visit requests.")
    elif role == "hospital_staff":
        if visit["hospital_id"] != user.get("authorized_hospital_id"):
            raise HTTPException(403, "You are not authorized to manage visits for this hospital.")
    elif role != "admin":
        raise HTTPException(403, "Unauthorized.")

    cur_status = visit["visit_status"]
    if body.visit_status != cur_status and body.visit_status not in VALID_VISIT_TRANSITIONS.get(cur_status, set()):
        raise HTTPException(422, f"Cannot transition visit from '{cur_status}' to '{body.visit_status}'.")

    now = datetime.now(timezone.utc)
    patch = {
        "visit_status": body.visit_status,
        "updated_at": now,
    }
    if body.staff_note is not None and role in ("hospital_staff", "admin"):
        patch["staff_note"] = body.staff_note.strip() or None
    if role in ("hospital_staff", "admin"):
        patch["handled_by"] = user["user_id"]

    db.visits.update_one({"visit_id": visit_id}, {"$set": patch})
    updated = db.visits.find_one({"visit_id": visit_id}, {"_id": 0})
    hosp = db.hospitals.find_one({"hospital_id": updated["hospital_id"]}, {"hospital_name": 1})
    hosp_name = hosp["hospital_name"] if hosp else updated["hospital_id"]

    if role in ("hospital_staff", "admin"):
        await create_and_push_notification(
            recipient_id=updated["patient_id"],
            title=f"Visit request {body.visit_status}",
            message=f"{hosp_name} marked your visit request as {body.visit_status}.",
            kind="visit_update",
            related_id=visit_id,
        )

    updated["hospital_name"] = hosp_name
    updated["created_at"] = iso(updated.get("created_at"))
    updated["updated_at"] = iso(updated.get("updated_at"))
    return {"visit": updated}


# ---------- Notifications ----------
@router.get("/notifications")
def list_notifications(
    limit: int = Query(40, ge=1, le=100),
    user: dict = Depends(current_user),
):
    db = get_db()
    rows = list(
        db.notifications.find({"recipient_id": user["user_id"]}, {"_id": 0})
        .sort("created_at", -1)
        .limit(limit)
    )
    unread = db.notifications.count_documents({"recipient_id": user["user_id"], "read": False})
    for r in rows:
        r["created_at"] = iso(r.get("created_at"))
    return {"notifications": rows, "unread_count": unread}


@router.patch("/notifications/{notification_id}/read")
def mark_notification_read(notification_id: str, user: dict = Depends(current_user)):
    res = get_db().notifications.update_one(
        {"notification_id": notification_id, "recipient_id": user["user_id"]},
        {"$set": {"read": True}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Notification not found.")
    return {"detail": "Marked as read."}


@router.post("/notifications/read-all")
def mark_all_notifications_read(user: dict = Depends(current_user)):
    res = get_db().notifications.update_many(
        {"recipient_id": user["user_id"], "read": False},
        {"$set": {"read": True}},
    )
    return {"updated_count": res.modified_count}
