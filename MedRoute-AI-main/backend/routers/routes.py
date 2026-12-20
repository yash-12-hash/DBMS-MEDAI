"""Integrated road routing endpoints (/api/routes, /api/routes/capabilities)."""
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from auth import limit_routes, optional_user
from database import get_db
from routing_service import RoutingServiceError, get_routing_provider, get_supported_modes

router = APIRouter(prefix="/api", tags=["routing"])


@router.get("/routes/capabilities")
def routing_capabilities():
    return {
        "provider": os.getenv("ROUTING_PROVIDER", "osrm").strip().lower(),
        "supported_modes": get_supported_modes(),
        "alternatives_supported": True,
    }


def _record_route_history_if_consented(
    user: Optional[dict],
    hospital_id: Optional[str],
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
    mode: str,
    primary_route: dict,
) -> None:
    if not user or not user.get("route_history_consent"):
        return
    db = get_db()
    retention_days = int(os.getenv("ROUTE_HISTORY_RETENTION_DAYS", "30"))
    now = datetime.now(timezone.utc)
    hosp_name = None
    if hospital_id:
        h = db.hospitals.find_one({"hospital_id": hospital_id}, {"hospital_name": 1})
        hosp_name = h.get("hospital_name") if h else None

    # Minimize retention of exact patient coordinates by rounding origin to 2 decimals (~1.1 km)
    db.route_history.insert_one({
        "route_id": f"RT-{uuid.uuid4().hex[:10].upper()}",
        "user_id": user["user_id"],
        "hospital_id": hospital_id,
        "hospital_name": hosp_name,
        "approx_origin": {"lat": round(origin_lat, 2), "lng": round(origin_lng, 2)},
        "destination": {"lat": dest_lat, "lng": dest_lng},
        "mode": mode,
        "distance_km": primary_route["distance_km"],
        "duration_minutes": primary_route["duration_minutes"],
        "created_at": now,
        "expires_at": now + timedelta(days=retention_days),
    })


@router.get("/routes", dependencies=[Depends(limit_routes)])
async def calculate_route(
    origin_lat: float = Query(..., ge=-90, le=90),
    origin_lng: float = Query(..., ge=-180, le=180),
    dest_lat: float = Query(..., ge=-90, le=90),
    dest_lng: float = Query(..., ge=-180, le=180),
    mode: Literal["driving", "walking", "cycling"] = "driving",
    alternatives: bool = True,
    hospital_id: Optional[str] = Query(default=None, max_length=32),
    save_history: bool = True,
    user: Optional[dict] = Depends(optional_user),
):
    provider = get_routing_provider()
    try:
        result = await provider.calculate_route(
            origin_lat=origin_lat,
            origin_lng=origin_lng,
            dest_lat=dest_lat,
            dest_lng=dest_lng,
            mode=mode,
            alternatives=alternatives,
        )
    except RoutingServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc

    if hospital_id:
        result["hospital_id"] = hospital_id

    if save_history:
        _record_route_history_if_consented(
            user=user,
            hospital_id=hospital_id,
            origin_lat=origin_lat,
            origin_lng=origin_lng,
            dest_lat=dest_lat,
            dest_lng=dest_lng,
            mode=mode,
            primary_route=result["primary_route"],
        )

    return result
