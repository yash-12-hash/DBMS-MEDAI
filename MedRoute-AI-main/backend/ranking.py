"""Transparent rule-based hospital ranking.

Step 1 - filter out unsuitable or unverified hospitals (with a stated reason).
Step 2 - rank the rest with a weighted sum of 0..1 normalised sub-scores.
This is an operational availability aid, NOT a medical triage or diagnosis tool.
"""
import math
from datetime import datetime, timezone
from typing import List, Optional

WEIGHTS = {
    # Emergency need: distance balanced with beds, crowd, and freshness so proximity alone cannot dominate.
    "emergency": {"distance": 0.25, "beds": 0.30, "crowd": 0.30, "freshness": 0.15},
    # General bed need: free general beds weighted highest; emergency service is a small bonus.
    "general": {"distance": 0.25, "beds": 0.40, "crowd": 0.10, "freshness": 0.15, "emergency_service": 0.10},
}
DISCLAIMER = (
    "Availability guidance based on hospital-reported figures, not a medical diagnosis, clinical triage, "
    "or admission guarantee. In an emergency call 112."
)


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _parse(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _minutes_text(age_s: float) -> str:
    m = int(age_s // 60)
    return "just now" if m < 1 else f"{m} min ago"


def _has_active_department(h: dict, department: str) -> bool:
    target = department.strip().lower()
    if not target:
        return True
    details = h.get("department_details")
    if isinstance(details, list) and details:
        return any(
            (d.get("department_name") or "").strip().lower() == target
            and d.get("department_status", "active") != "closed"
            for d in details
        )
    return any((d or "").strip().lower() == target for d in (h.get("departments") or []))


def _exclusion_reason(
    h: dict,
    dist: float,
    need: str,
    radius_km: float,
    age_s: Optional[float],
    department: Optional[str] = None,
    min_beds: int = 0,
    crowd_filter: Optional[str] = None,
    operating_status: Optional[str] = None,
) -> Optional[str]:
    if h.get("verification_status") == "suspended":
        return "Hospital listing is suspended"
    if h.get("operating_status") == "closed":
        return "Hospital is currently closed"
    if operating_status and operating_status != "all" and h.get("operating_status", "operational") != operating_status:
        return f"Operating status is {h.get('operating_status', 'operational')} (filtered for {operating_status})"
    if age_s is None or h.get("data_status") == "outdated":
        return "Status is outdated, so it cannot be verified as current"
    if dist > radius_km:
        return f"Outside the {radius_km:g} km search radius"
    if department and not _has_active_department(h, department):
        return f"Requested department ({department}) is unavailable at this hospital"
    if crowd_filter and crowd_filter != "all" and h.get("display_crowd_level") != crowd_filter:
        return f"Crowd level does not match filter ({crowd_filter})"
    if need == "emergency":
        if not h.get("emergency_available"):
            return "Emergency service currently unavailable"
        avail = h.get("available_emergency_beds") or 0
        if avail <= 0:
            return "No free emergency beds"
        if min_beds > 0 and avail < min_beds:
            return f"Fewer than {min_beds} free emergency beds"
        if h.get("crowd_index") is None:
            return "Emergency crowd level unavailable"
    else:
        avail = h.get("available_general_beds") or 0
        if avail <= 0:
            return "No free general beds"
        if min_beds > 0 and avail < min_beds:
            return f"Fewer than {min_beds} free general beds"
    return None


def rank_hospitals(
    hospitals: List[dict],
    lat: float,
    lng: float,
    need: str = "emergency",
    radius_km: float = 25.0,
    now: Optional[datetime] = None,
    department: Optional[str] = None,
    min_beds: int = 0,
    crowd_filter: Optional[str] = None,
    operating_status: Optional[str] = None,
    query: Optional[str] = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    weights = WEIGHTS[need]
    candidates, excluded = [], []
    q = (query or "").strip().lower()

    for h in hospitals:
        if q and q not in f"{h.get('hospital_name', '')} {h.get('address', '')}".lower():
            continue
        dist = h.get("distance_km")
        if dist is None:
            dist = haversine_km(lat, lng, h["lat"], h["lng"])
        last = _parse(h.get("last_updated"))
        age = (now - last).total_seconds() if last else None
        reason = _exclusion_reason(
            h, dist, need, radius_km, age,
            department=department,
            min_beds=min_beds,
            crowd_filter=crowd_filter,
            operating_status=operating_status,
        )
        if reason:
            excluded.append({
                "hospital_id": h["hospital_id"],
                "hospital_name": h["hospital_name"],
                "reason": reason,
            })
        else:
            candidates.append((h, dist, age))

    ranked = []
    if candidates:
        for h, dist, age in candidates:
            if need == "emergency":
                avail, total = h["available_emergency_beds"], h["total_emergency_beds"]
            else:
                avail, total = h["available_general_beds"], h["total_general_beds"]
            idx = h.get("crowd_index")
            # Normalize distance smoothly against search radius so proximity alone cannot dominate
            dist_score = max(0.0, 1.0 - min(dist, radius_km) / max(radius_km, 1.0))
            parts = {
                "distance": dist_score,
                "beds": (avail / total) if total > 0 else 0.0,
                "crowd": 0.5 if idx is None else max(0.0, 1.0 - min(idx, 100.0) / 100.0),
                "freshness": max(0.0, 1.0 - age / max(h["stale_after_seconds"], 1)),
                "emergency_service": 1.0 if h.get("emergency_available") else 0.0,
            }
            score = sum(weights[k] * parts[k] for k in weights)
            reasons = [f"Within {radius_km:g} km ({dist:.1f} km away)"]
            if department:
                reasons.append(f"Suitable department available ({department})")
            if h.get("emergency_available") and (h.get("available_emergency_beds") or 0) > 0:
                reasons.append("Emergency capacity available")
            if idx is not None and idx < 40:
                reasons.append(f"Lower reported crowd level ({idx:.0f}%)")
            elif idx is not None:
                reasons.append(f"{h['crowd_level'].capitalize()} reported crowd level ({idx:.0f}%)")
            reasons.append(f"{avail} of {total} {need} beds free")
            reasons.append(f"Verified {_minutes_text(age)}")

            ranked.append({
                "hospital_id": h["hospital_id"],
                "hospital_name": h["hospital_name"],
                "distance_km": round(dist, 2),
                "score": round(score * 100, 1),
                "breakdown": {k: round(parts[k], 3) for k in weights},
                "reasons": reasons,
                "explanation": "Highlighted because: " + ", ".join(reasons) + ".",
            })
        ranked.sort(key=lambda r: (-r["score"], r["distance_km"]))
        for i, r in enumerate(ranked, 1):
            r["rank"] = i

    message = None
    if not ranked:
        dept_note = f" offering {department}" if department else ""
        message = (
            f"No suitable hospital{dept_note} with verified current data was found within {radius_km:g} km. "
            "In an emergency call 112."
        )
    return {
        "need": need,
        "radius_km": radius_km,
        "department": department,
        "weights": weights,
        "ranked": ranked,
        "excluded": excluded,
        "message": message,
        "disclaimer": DISCLAIMER,
    }
