"""Request/domain models, validation rules, crowd/bed calculations, and serializers."""
import os
from datetime import datetime, timezone
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

LOW_MAX = 40.0    # below 40%  -> low
HIGH_MIN = 75.0   # above 75%  -> high (40-75 inclusive -> moderate)
MAX_COUNT = 100000

VALID_ROLES = ("patient", "hospital_staff", "admin")
VALID_ACCOUNT_STATUSES = ("active", "suspended")
VALID_VERIFICATION_STATUSES = ("verified", "pending", "suspended")
VALID_OPERATING_STATUSES = ("operational", "limited", "closed")
VALID_DEPARTMENT_STATUSES = ("active", "limited", "closed")
VALID_BED_TYPES = ("general", "emergency", "icu", "department")
VALID_VISIT_STATUSES = ("requested", "acknowledged", "cancelled", "completed")
VALID_VISIT_TRANSITIONS = {
    "requested": {"acknowledged", "cancelled"},
    "acknowledged": {"completed", "cancelled"},
    "cancelled": set(),
    "completed": set(),
}

COUNT_FIELDS = (
    "staffed_patient_capacity",
    "current_emergency_patients",
    "total_general_beds",
    "occupied_general_beds",
    "total_emergency_beds",
    "occupied_emergency_beds",
)
STATUS_FIELDS = COUNT_FIELDS + ("emergency_available",)
DERIVED_FIELDS = ("available_general_beds", "available_emergency_beds", "crowd_index", "crowd_level")
LABELS = {
    "staffed_patient_capacity": "Staffed patient capacity",
    "current_emergency_patients": "Current emergency patients",
    "total_general_beds": "Total general beds",
    "occupied_general_beds": "Occupied general beds",
    "total_emergency_beds": "Total emergency beds",
    "occupied_emergency_beds": "Occupied emergency beds",
    "emergency_available": "Emergency availability",
}


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=72)


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=72)
    phone: Optional[str] = Field(default=None, max_length=24)
    route_history_consent: bool = False

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: str) -> str:
        s = v.strip().lower()
        if "@" not in s or "." not in s.split("@")[-1]:
            raise ValueError("Provide a valid email address.")
        return s

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        s = v.strip()
        if len(s) < 2:
            raise ValueError("Name must be at least 2 characters.")
        return s


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=24)
    route_history_consent: Optional[bool] = None


def _count():
    return Field(default=None, ge=0, le=MAX_COUNT, strict=True)


class StatusUpdate(BaseModel):
    """All fields optional: omitted fields keep their stored value (empty body = re-confirm status)."""
    model_config = ConfigDict(extra="forbid")
    staffed_patient_capacity: Optional[int] = _count()
    current_emergency_patients: Optional[int] = _count()
    total_general_beds: Optional[int] = _count()
    occupied_general_beds: Optional[int] = _count()
    total_emergency_beds: Optional[int] = _count()
    occupied_emergency_beds: Optional[int] = _count()
    emergency_available: Optional[bool] = Field(default=None, strict=True)
    operating_status: Optional[Literal["operational", "limited", "closed"]] = None
    expected_version: Optional[int] = Field(default=None, ge=1, strict=True)
    change_reason: Optional[str] = Field(default=None, max_length=300)


class HospitalCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hospital_name: str = Field(min_length=2, max_length=160)
    address: str = Field(min_length=5, max_length=300)
    facility_type: str = Field(default="Multi-speciality Hospital", min_length=2, max_length=100)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    phone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[str] = Field(default=None, max_length=254)
    departments: List[str] = Field(default_factory=list, max_length=30)
    staffed_patient_capacity: int = Field(default=20, ge=0, le=MAX_COUNT)
    total_general_beds: int = Field(default=50, ge=0, le=MAX_COUNT)
    total_emergency_beds: int = Field(default=10, ge=0, le=MAX_COUNT)
    emergency_available: bool = True
    operating_status: Literal["operational", "limited", "closed"] = "operational"
    verification_status: Literal["verified", "pending", "suspended"] = "pending"
    is_simulated: bool = False


class HospitalProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hospital_name: Optional[str] = Field(default=None, min_length=2, max_length=160)
    address: Optional[str] = Field(default=None, min_length=5, max_length=300)
    facility_type: Optional[str] = Field(default=None, min_length=2, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[str] = Field(default=None, max_length=254)
    operating_status: Optional[Literal["operational", "limited", "closed"]] = None
    expected_version: Optional[int] = Field(default=None, ge=1, strict=True)


class DepartmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department_name: str = Field(min_length=2, max_length=80)
    available_services: List[str] = Field(default_factory=list, max_length=30)
    department_status: Literal["active", "limited", "closed"] = "active"
    total_beds: int = Field(default=0, ge=0, le=MAX_COUNT)
    occupied_beds: int = Field(default=0, ge=0, le=MAX_COUNT)


class DepartmentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department_name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    available_services: Optional[List[str]] = Field(default=None, max_length=30)
    department_status: Optional[Literal["active", "limited", "closed"]] = None


class BedInventoryUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    total_beds: Optional[int] = Field(default=None, ge=0, le=MAX_COUNT, strict=True)
    occupied_beds: Optional[int] = Field(default=None, ge=0, le=MAX_COUNT, strict=True)
    expected_version: Optional[int] = Field(default=None, ge=1, strict=True)
    change_reason: Optional[str] = Field(default=None, max_length=300)


class VisitCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hospital_id: str = Field(min_length=1, max_length=32)
    department_id: Optional[str] = Field(default=None, max_length=40)
    need_type: Literal["emergency", "general", "outpatient"] = "general"
    note: Optional[str] = Field(default=None, max_length=250)


class VisitStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    visit_status: Literal["requested", "acknowledged", "cancelled", "completed"]
    staff_note: Optional[str] = Field(default=None, max_length=250)


class SavedHospitalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hospital_id: str = Field(min_length=1, max_length=32)
    label: Optional[str] = Field(default=None, max_length=80)


class AdminUserCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=72)
    role: Literal["patient", "hospital_staff", "admin"] = "hospital_staff"
    authorized_hospital_id: Optional[str] = Field(default=None, max_length=32)
    phone: Optional[str] = Field(default=None, max_length=24)


class AdminUserUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Optional[Literal["patient", "hospital_staff", "admin"]] = None
    account_status: Optional[Literal["active", "suspended"]] = None
    authorized_hospital_id: Optional[str] = Field(default=None, max_length=32)


class AdminHospitalVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verification_status: Literal["verified", "pending", "suspended"]
    operating_status: Optional[Literal["operational", "limited", "closed"]] = None
    expected_version: Optional[int] = Field(default=None, ge=1, strict=True)
    reason: Optional[str] = Field(default=None, max_length=300)


class AdminSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stale_after_minutes: Optional[int] = Field(default=None, ge=1, le=1440)
    default_radius_km: Optional[float] = Field(default=None, gt=0, le=200)
    route_history_retention_days: Optional[int] = Field(default=None, ge=1, le=365)
    emergency_number: Optional[str] = Field(default=None, min_length=2, max_length=20)


def stale_after_seconds() -> int:
    return int(float(os.getenv("STALE_AFTER_MINUTES", "30")) * 60)


def as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def iso(dt: Optional[datetime]) -> Optional[str]:
    return as_utc(dt).isoformat().replace("+00:00", "Z") if isinstance(dt, datetime) else None


def validate_status(s: dict) -> list:
    errors = []
    for key in COUNT_FIELDS:
        v = s.get(key)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0 or v > MAX_COUNT:
            errors.append(f"{LABELS[key]} must be a whole number between 0 and {MAX_COUNT}.")
    if not isinstance(s.get("emergency_available"), bool):
        errors.append("Emergency availability must be true or false.")
    if errors:
        return errors
    if s["occupied_general_beds"] > s["total_general_beds"]:
        errors.append("Occupied general beds cannot exceed total general beds.")
    if s["occupied_emergency_beds"] > s["total_emergency_beds"]:
        errors.append("Occupied emergency beds cannot exceed total emergency beds.")
    return errors


def compute_crowd_index(patients, capacity) -> Optional[float]:
    """Crowd Index = current emergency patients / staffed ED capacity x 100. None if not computable."""
    if not isinstance(patients, (int, float)) or not isinstance(capacity, (int, float)):
        return None
    if capacity <= 0 or patients < 0:
        return None
    return round(patients / capacity * 100, 1)


def classify_crowd(index: Optional[float]) -> str:
    if index is None:
        return "unknown"
    if index < LOW_MAX:
        return "low"
    if index <= HIGH_MIN:
        return "moderate"
    return "high"


def derive(s: dict) -> dict:
    """Derived values. Bed occupancy and ED crowd are separate indicators."""
    index = compute_crowd_index(s["current_emergency_patients"], s["staffed_patient_capacity"])
    return {
        "available_general_beds": max(s["total_general_beds"] - s["occupied_general_beds"], 0),
        "available_emergency_beds": max(s["total_emergency_beds"] - s["occupied_emergency_beds"], 0),
        "crowd_index": index,
        "crowd_level": classify_crowd(index),
    }


PUBLIC_FIELDS = (
    "hospital_id", "hospital_name", "address", "facility_type", "departments", "location",
    *STATUS_FIELDS, *DERIVED_FIELDS,
)


def serialize_hospital(doc: dict, now: Optional[datetime] = None) -> dict:
    """JSON-safe hospital. Adds data freshness and DBMS metadata without breaking existing fields."""
    now = now or datetime.now(timezone.utc)
    last = doc.get("last_updated")
    last = as_utc(last) if isinstance(last, datetime) else None
    stale = stale_after_seconds()
    outdated = last is None or (now - last).total_seconds() > stale
    lng, lat = doc["location"]["coordinates"]
    out = {k: doc.get(k) for k in PUBLIC_FIELDS}
    out.update(
        lat=lat,
        lng=lng,
        last_updated=iso(last),
        data_status="outdated" if outdated else "live",
        display_crowd_level="unknown" if outdated else doc.get("crowd_level", "unknown"),
        stale_after_seconds=stale,
        is_simulated=bool(doc.get("is_simulated", True)),
        verification_status=doc.get("verification_status", "verified"),
        operating_status=doc.get("operating_status", "operational"),
        contact_info=doc.get("contact_info", {}),
        version=int(doc.get("version", 1)),
    )
    if doc.get("department_details") is not None:
        out["department_details"] = doc["department_details"]
    return out
