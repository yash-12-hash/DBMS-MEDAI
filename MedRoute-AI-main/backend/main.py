"""FastAPI application: REST API + WebSocket broadcast for MedRoute-AI."""
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Path, Query, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pymongo.errors import DuplicateKeyError, OperationFailure, PyMongoError

from auth import (
    create_access_token,
    current_user,
    decode_token,
    hash_password,
    limit_auth,
    revoke_token,
    sanitize_user,
    verify_password,
)
from database import (
    DatabaseUnavailable,
    TransactionRequiredError,
    apply_schema_validators,
    ensure_indexes,
    get_db,
    ping,
    run_with_transaction_or_fallback,
    supports_transactions,
)
from migrations import migrate_database
from models import (
    DERIVED_FIELDS,
    STATUS_FIELDS,
    LoginRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    StatusUpdate,
    derive,
    iso,
    serialize_hospital,
    validate_status,
)
from ranking import haversine_km, rank_hospitals
from routers import admin as admin_router
from routers import analytics as analytics_router
from routers import patient as patient_router
from routers import routes as routes_router
from routers import staff as staff_router
from websocket_manager import manager

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("hospital-api")
DB_DOWN_MSG = "Database is temporarily unavailable. Please try again shortly."


@asynccontextmanager
async def lifespan(_app):
    try:
        def _init_db():
            db = get_db()
            ensure_indexes(db)
            apply_schema_validators(db)
            migrate_database(db)

        await run_in_threadpool(_init_db)
        log.info("Database indexes, validators, and migrations ready")
    except Exception as exc:  # noqa: BLE001
        log.error("Database not ready at startup (%s). API will return 503 until it recovers.", type(exc).__name__)
    if not os.getenv("JWT_SECRET"):
        log.error("JWT_SECRET is not set; login will fail")
    yield


app = FastAPI(title="MedRoute-AI Hospital Discovery & Navigation API", version="2.0.0", lifespan=lifespan)
app.include_router(routes_router.router)
app.include_router(patient_router.router)
app.include_router(staff_router.router)
app.include_router(admin_router.router)
app.include_router(analytics_router.router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()],
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(PyMongoError)
async def _mongo_error(_req, exc):
    log.error("MongoDB error: %s", type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": DB_DOWN_MSG})


@app.exception_handler(DatabaseUnavailable)
async def _db_unavailable(_req, exc):
    log.error("Database unavailable: %s", exc)
    return JSONResponse(status_code=503, content={"detail": DB_DOWN_MSG})


@app.exception_handler(TransactionRequiredError)
async def _tx_required(_req, exc):
    log.error("Transaction requirement unmet: %s", exc)
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def _unexpected(_req, exc):
    log.exception("Unhandled error: %s", type(exc).__name__)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong on the server."})


# ---------- helpers ----------
def _now_iso() -> str:
    return iso(datetime.now(timezone.utc))


def _attach_departments(db, docs: list) -> list:
    if not docs:
        return []
    hids = [d["hospital_id"] for d in docs]
    dept_map: dict[str, list] = {hid: [] for hid in hids}
    for dep in db.departments.find({"hospital_id": {"$in": hids}}, {"_id": 0}):
        dep["created_at"] = iso(dep.get("created_at"))
        dep["updated_at"] = iso(dep.get("updated_at"))
        dept_map.setdefault(dep["hospital_id"], []).append(dep)
    for d in docs:
        d["department_details"] = dept_map.get(d["hospital_id"], [])
    return docs


def load_hospitals(limit: int = 200) -> list:
    db = get_db()
    docs = list(db.hospitals.find({}, {"_id": 0}).sort("hospital_id", 1).limit(limit))
    _attach_departments(db, docs)
    return [serialize_hospital(d) for d in docs]


def query_nearby_hospitals_db(
    lat: float,
    lng: float,
    radius_km: float,
    limit: int = 50,
    query_filter: Optional[dict] = None,
) -> list:
    """Filter nearby hospitals at the MongoDB level via $geoNear before Python scoring."""
    db = get_db()
    geo_stage = {
        "$geoNear": {
            "near": {"type": "Point", "coordinates": [lng, lat]},
            "distanceField": "_geo_distance_m",
            "maxDistance": radius_km * 1000,
            "spherical": True,
            **({"query": query_filter} if query_filter else {}),
        }
    }
    docs = None
    try:
        docs = list(db.hospitals.aggregate([geo_stage, {"$project": {"_id": 0}}, {"$limit": limit}]))
    except (OperationFailure, NotImplementedError):
        docs = None

    if docs is None:
        # Fallback for mongomock or environments without $geoNear aggregation
        base_q = dict(query_filter or {})
        raw = list(db.hospitals.find(base_q, {"_id": 0}).limit(limit * 4))
        enriched = []
        for d in raw:
            dlng, dlat = d["location"]["coordinates"]
            dist_km = haversine_km(lat, lng, dlat, dlng)
            if dist_km <= radius_km:
                d["_geo_distance_m"] = dist_km * 1000.0
                enriched.append(d)
        enriched.sort(key=lambda x: x["_geo_distance_m"])
        docs = enriched[:limit]

    _attach_departments(db, docs)
    out = []
    for d in docs:
        dist_m = d.pop("_geo_distance_m", None)
        sh = serialize_hospital(d)
        if dist_m is not None:
            sh["distance_km"] = round(dist_m / 1000.0, 2)
        else:
            sh["distance_km"] = round(haversine_km(lat, lng, sh["lat"], sh["lng"]), 2)
        out.append(sh)
    return out


def with_distance(h: dict, lat: float, lng: float) -> dict:
    return {**h, "distance_km": round(haversine_km(lat, lng, h["lat"], h["lng"]), 2)}


def apply_status_update(
    hospital_id: str,
    patch: dict,
    user: dict,
    expected_version: Optional[int] = None,
    change_reason: Optional[str] = None,
    operating_status: Optional[str] = None,
) -> dict:
    """Update hospital status, normalized hospital_status, bed_inventory, and status_history atomically."""
    db = get_db()
    doc = db.hospitals.find_one({"hospital_id": hospital_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Hospital not found.")

    current_version = int(doc.get("version", 1))
    if expected_version is not None and expected_version != current_version:
        raise HTTPException(
            409,
            f"Hospital status was updated by someone else (expected version {expected_version}, "
            f"current version {current_version}). Refresh and try again.",
        )

    merged = {k: doc.get(k) for k in STATUS_FIELDS}
    merged.update(patch)
    errors = validate_status(merged)
    if errors:
        raise HTTPException(422, errors)

    now = datetime.now(timezone.utc)
    derived = derive(merged)
    next_version = current_version + 1
    next_op_status = operating_status or doc.get("operating_status", "operational")
    new_fields = {
        **merged,
        **derived,
        "operating_status": next_op_status,
        "last_updated": now,
        "updated_at": now,
        "version": next_version,
    }
    snapshot_keys = STATUS_FIELDS + DERIVED_FIELDS + ("operating_status", "last_updated")
    prev_snapshot = {k: doc.get(k) for k in snapshot_keys}
    upd_snapshot = {k: new_fields.get(k) for k in snapshot_keys}
    reason = change_reason or "Staff availability update"

    prev_hs = db.hospital_status.find_one({"hospital_id": hospital_id}, {"_id": 0})
    prev_gen = db.bed_inventory.find_one({"hospital_id": hospital_id, "department_id": None, "bed_type": "general"}, {"_id": 0})
    prev_er = db.bed_inventory.find_one({"hospital_id": hospital_id, "department_id": None, "bed_type": "emergency"}, {"_id": 0})
    history_id = f"HST-{uuid.uuid4().hex[:12].upper()}"
    tracker = {"hosp": False, "hs": False, "gen": False, "er": False, "history": False}

    def _do_writes(session):
        updated_doc = db.hospitals.find_one_and_update(
            {"hospital_id": hospital_id, "version": current_version},
            {"$set": new_fields},
            return_document=True,
            session=session,
        )
        if not updated_doc:
            if "version" not in doc:
                updated_doc = db.hospitals.find_one_and_update(
                    {"hospital_id": hospital_id, "version": {"$exists": False}},
                    {"$set": new_fields},
                    return_document=True,
                    session=session,
                )
            if not updated_doc:
                raise HTTPException(
                    409,
                    "Concurrent status modification detected. Please refresh and retry.",
                )
        tracker["hosp"] = True

        db.hospital_status.update_one(
            {"hospital_id": hospital_id},
            {
                "$set": {
                    "hospital_id": hospital_id,
                    "staffed_patient_capacity": merged["staffed_patient_capacity"],
                    "current_emergency_patients": merged["current_emergency_patients"],
                    "emergency_available": merged["emergency_available"],
                    "crowd_index": derived["crowd_index"],
                    "crowd_level": derived["crowd_level"],
                    "operating_status": next_op_status,
                    "last_updated": now,
                    "version": next_version,
                }
            },
            upsert=True,
            session=session,
        )
        tracker["hs"] = True

        for bed_type, tot_k, occ_k, avail_k, t_key in (
            ("general", "total_general_beds", "occupied_general_beds", "available_general_beds", "gen"),
            ("emergency", "total_emergency_beds", "occupied_emergency_beds", "available_emergency_beds", "er"),
        ):
            db.bed_inventory.update_one(
                {"hospital_id": hospital_id, "department_id": None, "bed_type": bed_type},
                {
                    "$set": {
                        "inventory_id": f"{hospital_id}-INV-{bed_type.upper()}",
                        "hospital_id": hospital_id,
                        "department_id": None,
                        "bed_type": bed_type,
                        "total_beds": merged[tot_k],
                        "occupied_beds": merged[occ_k],
                        "available_beds": derived[avail_k],
                        "last_updated": now,
                        "version": next_version,
                    }
                },
                upsert=True,
                session=session,
            )
            tracker[t_key] = True

        db.status_history.insert_one(
            {
                "history_id": history_id,
                "hospital_id": hospital_id,
                "changed_by": user["user_id"],
                "updated_by": user["user_id"],
                "previous_values": prev_snapshot,
                "previous_status": prev_snapshot,
                "updated_values": upd_snapshot,
                "updated_status": upd_snapshot,
                "timestamp": now,
                "updated_at": now,
                "change_reason": reason,
                "is_simulated": bool(doc.get("is_simulated", True)),
            },
            session=session,
        )
        tracker["history"] = True
        return updated_doc

    def _rollback():
        # Compensating rollback: delete newly created records, restore pre-existing ones (version-guarded)
        if tracker["history"]:
            db.status_history.delete_one({"history_id": history_id})
        if tracker["er"]:
            if prev_er is None:
                db.bed_inventory.delete_one({"inventory_id": f"{hospital_id}-INV-EMERGENCY", "version": next_version})
            else:
                db.bed_inventory.replace_one({"inventory_id": prev_er["inventory_id"], "version": next_version}, prev_er)
        if tracker["gen"]:
            if prev_gen is None:
                db.bed_inventory.delete_one({"inventory_id": f"{hospital_id}-INV-GENERAL", "version": next_version})
            else:
                db.bed_inventory.replace_one({"inventory_id": prev_gen["inventory_id"], "version": next_version}, prev_gen)
        if tracker["hs"]:
            if prev_hs is None:
                db.hospital_status.delete_one({"hospital_id": hospital_id, "version": next_version})
            else:
                db.hospital_status.replace_one({"hospital_id": hospital_id, "version": next_version}, prev_hs)
        if tracker["hosp"]:
            db.hospitals.replace_one({"hospital_id": hospital_id, "version": next_version}, doc)

    _mode, updated = run_with_transaction_or_fallback(db, _do_writes, rollback_fn=_rollback)
    return serialize_hospital(updated, now)


# ---------- REST ----------
@app.get("/api/health")
def health():
    db_ok = ping()
    tx_supported = supports_transactions(get_db().client) if db_ok else False
    return {
        "status": "ok" if db_ok else "degraded",
        "database": "connected" if db_ok else "unavailable",
        "transactions": "replica_set" if tx_supported else "standalone_fallback",
        "websocket_clients": manager.count,
        "server_time": _now_iso(),
    }


@app.post("/api/auth/register", status_code=201, dependencies=[Depends(limit_auth)])
def register(body: RegisterRequest):
    db = get_db()
    now = datetime.now(timezone.utc)
    user_doc = {
        "user_id": f"UP-{uuid.uuid4().hex[:10].upper()}",
        "name": body.name,
        "email": body.email,
        "password_hash": hash_password(body.password),
        "role": "patient",
        "authorized_hospital_id": None,
        "phone": body.phone.strip() if body.phone else None,
        "account_status": "active",
        "route_history_consent": bool(body.route_history_consent),
        "created_at": now,
        "updated_at": now,
    }
    try:
        if db.users.find_one({"email": body.email}, {"_id": 1}):
            raise HTTPException(409, "An account with this email already exists.")
        db.users.insert_one(user_doc)
    except DuplicateKeyError as exc:
        raise HTTPException(409, "An account with this email already exists.") from exc

    token, _jti, _exp = create_access_token(user_doc)
    return {"access_token": token, "token_type": "bearer", "user": sanitize_user(user_doc)}


@app.post("/api/auth/login", dependencies=[Depends(limit_auth)])
def login(body: LoginRequest):
    user = get_db().users.find_one({"email": body.email.strip().lower()})
    if not user or not verify_password(body.password, user.get("password_hash", "")):
        raise HTTPException(401, "Invalid email or password.")
    if user.get("account_status", "active") != "active":
        raise HTTPException(403, "This account is suspended. Contact an administrator.")
    token, _jti, _exp = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": sanitize_user(user),
    }


@app.post("/api/auth/logout")
def logout(user: dict = Depends(current_user)):
    revoke_token(user.get("_token_jti"), user.get("_token_exp"))
    return {"detail": "Signed out successfully."}


@app.get("/api/auth/me")
def get_me(user: dict = Depends(current_user)):
    return {"user": sanitize_user(user)}


@app.patch("/api/auth/me")
def update_me(body: ProfileUpdateRequest, user: dict = Depends(current_user)):
    patch = body.model_dump(exclude_none=True)
    if "name" in patch:
        patch["name"] = patch["name"].strip()
    if "phone" in patch:
        patch["phone"] = patch["phone"].strip() or None
    if patch:
        patch["updated_at"] = datetime.now(timezone.utc)
        get_db().users.update_one({"user_id": user["user_id"]}, {"$set": patch})
    updated = get_db().users.find_one({"user_id": user["user_id"]}, {"_id": 0, "password_hash": 0})
    return {"user": sanitize_user(updated)}


@app.get("/api/departments")
def list_network_departments():
    db = get_db()
    rows = list(db.departments.find({"department_status": {"$ne": "closed"}}, {"_id": 0, "department_name": 1}))
    names = sorted({r["department_name"] for r in rows if r.get("department_name")})
    if not names:
        # Fallback to hospital tags if departments collection empty
        hrows = list(db.hospitals.find({}, {"_id": 0, "departments": 1}))
        names = sorted({d for h in hrows for d in (h.get("departments") or [])})
    return {"departments": names}


@app.get("/api/hospitals")
def list_hospitals(
    lat: Optional[float] = Query(None, ge=-90, le=90),
    lng: Optional[float] = Query(None, ge=-180, le=180),
    department: Optional[str] = Query(None, max_length=80),
    q: Optional[str] = Query(None, max_length=100),
    operating_status: Optional[str] = Query(None, max_length=20),
    emergency_available: Optional[bool] = Query(None),
    min_beds: int = Query(0, ge=0, le=10000),
    limit: int = Query(100, ge=1, le=200),
):
    if (lat is None) != (lng is None):
        raise HTTPException(422, "Provide both lat and lng, or neither.")
    hospitals = load_hospitals(limit=limit)
    if department:
        target = department.strip().lower()
        hospitals = [
            h for h in hospitals
            if any(
                (d.get("department_name") or "").strip().lower() == target and d.get("department_status", "active") != "closed"
                for d in (h.get("department_details") or [])
            ) or (not h.get("department_details") and any(d.lower() == target for d in (h.get("departments") or [])))
        ]
    if q:
        needle = q.strip().lower()
        hospitals = [h for h in hospitals if needle in f"{h['hospital_name']} {h['address']}".lower()]
    if operating_status and operating_status != "all":
        hospitals = [h for h in hospitals if h.get("operating_status", "operational") == operating_status]
    if emergency_available is not None:
        hospitals = [h for h in hospitals if bool(h.get("emergency_available")) is emergency_available]
    if min_beds > 0:
        hospitals = [
            h for h in hospitals
            if (h.get("available_emergency_beds") or 0) >= min_beds or (h.get("available_general_beds") or 0) >= min_beds
        ]
    if lat is not None:
        hospitals = sorted((with_distance(h, lat, lng) for h in hospitals), key=lambda h: h["distance_km"])
    out = {"hospitals": hospitals, "count": len(hospitals), "server_time": _now_iso()}
    if not hospitals:
        out["message"] = "No hospital records found matching the criteria."
    return out


@app.get("/api/hospitals/nearby")
def nearby_hospitals(
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    radius_km: float = Query(25, gt=0, le=200),
    limit: int = Query(20, ge=1, le=50),
):
    hospitals = query_nearby_hospitals_db(lat, lng, radius_km, limit=limit)
    return {"hospitals": hospitals, "count": len(hospitals), "radius_km": radius_km, "server_time": _now_iso()}


@app.get("/api/hospitals/{hospital_id}")
def get_hospital(hospital_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,32}$")):
    db = get_db()
    doc = db.hospitals.find_one({"hospital_id": hospital_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Hospital not found.")
    depts = list(db.departments.find({"hospital_id": hospital_id}, {"_id": 0}))
    for d in depts:
        d["created_at"] = iso(d.get("created_at"))
        d["updated_at"] = iso(d.get("updated_at"))
    doc["department_details"] = depts
    return {"hospital": serialize_hospital(doc)}


@app.patch("/api/hospitals/{hospital_id}/status")
async def update_status(
    body: StatusUpdate,
    hospital_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,32}$"),
    user: dict = Depends(current_user),
):
    if user.get("role") != "hospital_staff" or user.get("authorized_hospital_id") != hospital_id:
        raise HTTPException(403, "You are not authorized to update this hospital.")
    raw = body.model_dump(exclude_none=True)
    expected_version = raw.pop("expected_version", None)
    change_reason = raw.pop("change_reason", None)
    operating_status = raw.pop("operating_status", None)
    hospital = await run_in_threadpool(
        apply_status_update,
        hospital_id,
        raw,
        user,
        expected_version,
        change_reason,
        operating_status,
    )
    await manager.broadcast({"type": "hospital_update", "hospital": hospital, "server_time": _now_iso()})
    return {"hospital": hospital}


@app.get("/api/recommendations")
def recommendations(
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    need: Literal["emergency", "general"] = "emergency",
    radius_km: float = Query(25, gt=0, le=200),
    department: Optional[str] = Query(None, max_length=80),
    min_beds: int = Query(0, ge=0, le=10000),
    crowd_level: Optional[str] = Query(None, max_length=20),
    operating_status: Optional[str] = Query(None, max_length=20),
    q: Optional[str] = Query(None, max_length=100),
):
    nearby = query_nearby_hospitals_db(lat, lng, radius_km, limit=100)
    result = rank_hospitals(
        nearby,
        lat,
        lng,
        need=need,
        radius_km=radius_km,
        department=department,
        min_beds=min_beds,
        crowd_filter=crowd_level,
        operating_status=operating_status,
        query=q,
    )
    result["server_time"] = _now_iso()
    return result


# ---------- WebSocket ----------
async def send_snapshot(ws: WebSocket) -> None:
    try:
        hospitals = await run_in_threadpool(load_hospitals)
        await ws.send_json({"type": "snapshot", "hospitals": hospitals, "server_time": _now_iso()})
    except WebSocketDisconnect:
        raise
    except Exception as exc:  # noqa: BLE001
        log.error("Snapshot failed: %s", type(exc).__name__)
        await ws.send_json({"type": "error", "message": "Live hospital data is temporarily unavailable."})


@app.websocket("/ws/hospitals")
async def ws_hospitals(ws: WebSocket):
    await manager.connect(ws)
    try:
        await send_snapshot(ws)  # latest data on every (re)connection
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_json({"type": "pong"})
            elif msg == "snapshot":
                await send_snapshot(ws)
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(ws)


@app.websocket("/ws/notifications")
async def ws_notifications(ws: WebSocket, token: Optional[str] = Query(None)):
    """Authenticated user-scoped notification stream (never exposes patient data to other users)."""
    if not token:
        await ws.close(code=1008)
        return
    try:
        claims = decode_token(token)
        user = await run_in_threadpool(
            lambda: get_db().users.find_one({"user_id": claims.get("sub")}, {"_id": 0, "password_hash": 0})
        )
        if not user or user.get("account_status", "active") != "active":
            await ws.close(code=1008)
            return
    except HTTPException:
        await ws.close(code=1008)
        return

    user_id = user["user_id"]
    await manager.connect_user(user_id, ws)
    try:
        await ws.send_json({"type": "connected", "user_id": user_id, "server_time": _now_iso()})
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect_user(user_id, ws)
