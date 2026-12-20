"""Real-data analytics endpoint grounded strictly in actual MongoDB records."""
from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from auth import require_admin
from database import get_db
from models import iso, serialize_hospital

router = APIRouter(prefix="/api/admin", tags=["analytics"])


def _parse_date(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError as exc:
        raise HTTPException(422, f"Invalid date filter: {val}") from exc


@router.get("/analytics")
def get_analytics(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    user: dict = Depends(require_admin),
):
    db = get_db()
    s_dt = _parse_date(start_date)
    e_dt = _parse_date(end_date)

    raw_hospitals = list(db.hospitals.find({}, {"_id": 0}).sort("hospital_id", 1))
    hospitals = [serialize_hospital(h) for h in raw_hospitals]

    summary = {
        "total_hospitals": len(hospitals),
        "operational_hospitals": sum(1 for h in hospitals if h.get("operating_status") == "operational"),
        "verified_hospitals": sum(1 for h in hospitals if h.get("verification_status") == "verified"),
        "live_hospitals": sum(1 for h in hospitals if h.get("data_status") == "live"),
        "simulated_hospitals": sum(1 for h in hospitals if h.get("is_simulated")),
        "total_general_beds": sum(h.get("total_general_beds") or 0 for h in hospitals),
        "available_general_beds": sum(h.get("available_general_beds") or 0 for h in hospitals),
        "total_emergency_beds": sum(h.get("total_emergency_beds") or 0 for h in hospitals),
        "available_emergency_beds": sum(h.get("available_emergency_beds") or 0 for h in hospitals),
    }

    # Crowd distribution from current records
    crowd_counts = {"low": 0, "moderate": 0, "high": 0, "unknown": 0}
    for h in hospitals:
        lvl = h.get("display_crowd_level", "unknown")
        crowd_counts[lvl if lvl in crowd_counts else "unknown"] += 1
    crowd_distribution = [{"level": k, "count": v} for k, v in crowd_counts.items()]

    # Department availability from departments collection
    dept_stats: dict[str, dict] = {}
    for dep in db.departments.find({}, {"_id": 0}):
        name = dep.get("department_name", "Unknown")
        bucket = dept_stats.setdefault(name, {"department": name, "active": 0, "limited": 0, "closed": 0, "total_hospitals": 0})
        st = dep.get("department_status", "active")
        if st in bucket:
            bucket[st] += 1
        bucket["total_hospitals"] += 1
    department_availability = sorted(dept_stats.values(), key=lambda x: (-x["active"], x["department"]))

    # Hospital bed snapshot for bar comparison
    hospital_capacity = [
        {
            "hospital_id": h["hospital_id"],
            "hospital_name": h["hospital_name"],
            "available_general_beds": h["available_general_beds"],
            "occupied_general_beds": h["occupied_general_beds"],
            "available_emergency_beds": h["available_emergency_beds"],
            "occupied_emergency_beds": h["occupied_emergency_beds"],
            "crowd_index": h["crowd_index"],
            "is_simulated": h["is_simulated"],
        }
        for h in hospitals
    ]

    # Historical status_history trends (strictly actual DB records, never fabricated)
    hist_query: dict = {}
    if s_dt or e_dt:
        tq = {}
        if s_dt:
            tq["$gte"] = s_dt
        if e_dt:
            tq["$lte"] = e_dt
        hist_query["updated_at"] = tq

    history_rows = list(db.status_history.find(hist_query, {"_id": 0}).sort("updated_at", 1).limit(500))
    hosp_names = {h["hospital_id"]: h["hospital_name"] for h in hospitals}
    changes_by_hosp: dict[str, int] = defaultdict(int)
    occupancy_trends = []
    for row in history_rows:
        hid = row.get("hospital_id")
        changes_by_hosp[hid] += 1
        upd = row.get("updated_values") or row.get("updated_status") or {}
        tot_g = upd.get("total_general_beds")
        occ_g = upd.get("occupied_general_beds")
        cap = upd.get("staffed_patient_capacity")
        pts = upd.get("current_emergency_patients")
        ts = row.get("timestamp") or row.get("updated_at")
        if tot_g is not None or cap is not None:
            occupancy_trends.append({
                "timestamp": iso(ts),
                "label": ts.strftime("%m-%d %H:%M") if isinstance(ts, datetime) else "",
                "hospital_id": hid,
                "hospital_name": hosp_names.get(hid, hid),
                "general_occupancy_pct": round((occ_g / tot_g) * 100, 1) if isinstance(tot_g, (int, float)) and tot_g > 0 and occ_g is not None else None,
                "crowd_index": round((pts / cap) * 100, 1) if isinstance(cap, (int, float)) and cap > 0 and pts is not None else None,
                "is_simulated": bool(row.get("is_simulated", False)),
            })

    status_changes_by_hospital = [
        {"hospital_id": hid, "hospital_name": hosp_names.get(hid, hid), "changes": cnt}
        for hid, cnt in sorted(changes_by_hosp.items())
    ]

    # Route search & visit activity statistics
    route_q: dict = {}
    visit_q: dict = {}
    if s_dt or e_dt:
        tq = {}
        if s_dt:
            tq["$gte"] = s_dt
        if e_dt:
            tq["$lte"] = e_dt
        route_q["created_at"] = tq
        visit_q["created_at"] = tq

    route_rows = list(db.route_history.find(route_q, {"_id": 0, "mode": 1, "created_at": 1}).limit(500))
    routes_by_mode: dict[str, int] = defaultdict(int)
    for rr in route_rows:
        routes_by_mode[rr.get("mode", "driving")] += 1

    visit_rows = list(db.visits.find(visit_q, {"_id": 0, "visit_status": 1}).limit(500))
    visits_by_status: dict[str, int] = defaultdict(int)
    for vr in visit_rows:
        visits_by_status[vr.get("visit_status", "requested")] += 1

    summary["total_status_changes"] = len(history_rows)
    summary["total_route_searches"] = len(route_rows)
    summary["total_visits"] = len(visit_rows)

    return {
        "summary": summary,
        "crowd_distribution": crowd_distribution,
        "department_availability": department_availability,
        "hospital_capacity": hospital_capacity,
        "occupancy_trends": occupancy_trends,
        "status_changes_by_hospital": status_changes_by_hospital,
        "search_activity": {
            "total_saved_routes": len(route_rows),
            "by_mode": [{"mode": m, "count": c} for m, c in routes_by_mode.items()],
        },
        "visit_activity": {
            "total_visits": len(visit_rows),
            "by_status": [{"status": s, "count": c} for s, c in visits_by_status.items()],
        },
        "data_provenance": {
            "current_operational": "Computed live from hospitals, departments, and bed_inventory collections.",
            "historical_recorded": "Aggregated from actual status_history, route_history, and visits records (no points fabricated).",
            "simulated_notice": f"{summary['simulated_hospitals']} of {summary['total_hospitals']} hospitals are marked is_simulated=true.",
        },
    }
