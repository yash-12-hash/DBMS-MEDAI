"""Pluggable road-routing service (OSRM default, configurable via environment variables).

Supports configurable travel profiles via ROUTING_SUPPORTED_MODES (defaults to 'driving'
because the public OSRM demo server only provides reliable car routing).
Never fabricates straight-line geometry or fixed-speed ETAs when the routing provider fails.
"""
import logging
import os
from dataclasses import dataclass
from typing import Any, Dict, List

import httpx

log = logging.getLogger("hospital-api")

OSRM_PROFILES = {
    "driving": "driving",
    "walking": "foot",
    "cycling": "cycling",
}

ETA_DISCLAIMER = (
    "Road distance and duration are provided by the configured routing engine and are estimates only; "
    "actual arrival times depend on traffic and road conditions."
)


class RoutingServiceError(Exception):
    """Raised when the external routing provider fails or returns an invalid route."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def get_supported_modes() -> List[str]:
    """Return enabled routing travel modes from ROUTING_SUPPORTED_MODES (default: ['driving'])."""
    raw = os.getenv("ROUTING_SUPPORTED_MODES", "driving")
    modes = [m.strip().lower() for m in raw.split(",") if m.strip().lower() in OSRM_PROFILES]
    return modes or ["driving"]


def _format_step_instruction(step: dict) -> str:
    maneuver = step.get("maneuver") or {}
    m_type = (maneuver.get("type") or "continue").replace("_", " ").capitalize()
    modifier = maneuver.get("modifier")
    name = (step.get("name") or "").strip()
    if maneuver.get("type") == "depart":
        base = "Depart"
    elif maneuver.get("type") == "arrive":
        return f"Arrive at destination{f' ({name})' if name else ''}"
    elif modifier:
        base = f"{m_type} {modifier}"
    else:
        base = m_type
    return f"{base} onto {name}" if name else base


def _normalize_osrm_route(route: dict, idx: int) -> dict:
    geometry = route.get("geometry")
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString" or not geometry.get("coordinates"):
        raise RoutingServiceError("Routing provider returned invalid route geometry.", 502)

    distance_m = float(route.get("distance") or 0.0)
    duration_s = float(route.get("duration") or 0.0)
    legs = route.get("legs") or []

    steps: List[dict] = []
    summaries = []
    for leg in legs:
        if leg.get("summary"):
            summaries.append(leg["summary"])
        for st in leg.get("steps") or []:
            maneuver = st.get("maneuver") or {}
            steps.append({
                "instruction": _format_step_instruction(st),
                "distance_meters": round(float(st.get("distance") or 0.0), 1),
                "duration_seconds": round(float(st.get("duration") or 0.0), 1),
                "name": st.get("name") or "",
                "maneuver_type": maneuver.get("type") or "turn",
                "maneuver_modifier": maneuver.get("modifier"),
                "location": maneuver.get("location"),
            })

    return {
        "route_index": idx,
        "geometry": geometry,
        "distance_meters": round(distance_m, 1),
        "distance_km": round(distance_m / 1000.0, 2),
        "duration_seconds": round(duration_s, 1),
        "duration_minutes": max(1, round(duration_s / 60.0)) if duration_s > 0 else 0,
        "summary": ", ".join(s for s in summaries if s) or f"Route {idx + 1}",
        "steps": steps,
    }


@dataclass
class OSRMRoutingProvider:
    base_url: str
    timeout_seconds: float = 8.0

    async def calculate_route(
        self,
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
        mode: str = "driving",
        alternatives: bool = True,
    ) -> Dict[str, Any]:
        supported = get_supported_modes()
        if mode not in supported:
            raise RoutingServiceError(
                f"Travel mode '{mode}' is not enabled on the configured routing server "
                f"(supported modes: {', '.join(supported)}).",
                422,
            )
        profile = OSRM_PROFILES.get(mode)
        if not profile:
            raise RoutingServiceError(f"Unsupported travel mode: {mode}", 422)

        coords = f"{origin_lng},{origin_lat};{dest_lng},{dest_lat}"
        url = f"{self.base_url.rstrip('/')}/route/v1/{profile}/{coords}"
        params = {
            "overview": "full",
            "geometries": "geojson",
            "steps": "true",
            "alternatives": "true" if alternatives else "false",
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                headers={"User-Agent": "MedRoute-AI/2.0"},
            ) as client:
                resp = await client.get(url, params=params)
        except httpx.TimeoutException as exc:
            log.warning("Routing provider timeout: %s", exc)
            raise RoutingServiceError("Routing service timed out. Please retry.", 504) from exc
        except httpx.HTTPError as exc:
            log.warning("Routing provider HTTP error: %s", type(exc).__name__)
            raise RoutingServiceError("Could not reach the routing service. Please retry.", 502) from exc

        if resp.status_code >= 500:
            raise RoutingServiceError("Routing service is temporarily unavailable. Please retry.", 502)
        if resp.status_code >= 400:
            raise RoutingServiceError(
                f"Routing provider could not calculate a '{mode}' route for these coordinates.",
                422 if resp.status_code == 400 else 502,
            )

        try:
            payload = resp.json()
        except ValueError as exc:
            raise RoutingServiceError("Invalid response from routing provider.", 502) from exc

        if payload.get("code") != "Ok" or not payload.get("routes"):
            msg = payload.get("message") or "No drivable road route was found between these coordinates."
            raise RoutingServiceError(msg, 422 if payload.get("code") == "NoRoute" else 502)

        normalized = [_normalize_osrm_route(r, idx) for idx, r in enumerate(payload["routes"])]
        return {
            "status": "ok",
            "provider": {
                "name": "osrm",
                "mode_profile": profile,
                "supported_modes": supported,
                "disclaimer": ETA_DISCLAIMER,
            },
            "mode": mode,
            "origin": {"lat": origin_lat, "lng": origin_lng},
            "destination": {"lat": dest_lat, "lng": dest_lng},
            "primary_route": normalized[0],
            "alternatives": normalized[1:],
            "routes": normalized,
        }


def get_routing_provider() -> OSRMRoutingProvider:
    provider_name = os.getenv("ROUTING_PROVIDER", "osrm").strip().lower()
    if provider_name != "osrm":
        raise RoutingServiceError(f"Configured routing provider '{provider_name}' is not supported.", 500)
    base_url = os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org").strip()
    timeout = float(os.getenv("ROUTING_TIMEOUT_SECONDS", "8"))
    return OSRMRoutingProvider(base_url=base_url, timeout_seconds=timeout)
