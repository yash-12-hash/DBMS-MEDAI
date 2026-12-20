"""MongoDB connection, indexes, schema validation, and transaction/concurrency helpers."""
import logging
import os
from typing import Any, Callable, Optional, Tuple

from dotenv import load_dotenv
from pymongo import ASCENDING, DESCENDING, GEOSPHERE, MongoClient
from pymongo.errors import OperationFailure, PyMongoError

load_dotenv()
log = logging.getLogger("hospital-api")


class DatabaseUnavailable(Exception):
    """Raised when the database is not configured."""


class TransactionRequiredError(Exception):
    """Raised when REQUIRE_TRANSACTIONS=true but MongoDB is standalone."""


_client: Optional[MongoClient] = None


def get_client() -> MongoClient:
    global _client
    if _client is None:
        uri = os.getenv("MONGODB_URI")
        if not uri:
            raise DatabaseUnavailable("MONGODB_URI is not set")
        _client = MongoClient(
            uri,
            serverSelectionTimeoutMS=int(os.getenv("MONGO_TIMEOUT_MS", "3000")),
            tz_aware=True,
        )
    return _client


def get_db():
    return get_client()[os.getenv("DB_NAME", "medroute_db")]


_NON_NEG_INT = {"bsonType": ["int", "long"], "minimum": 0, "maximum": 100000}

COLLECTION_VALIDATORS = {
    "users": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["user_id", "name", "email", "password_hash", "role", "account_status"],
            "properties": {
                "user_id": {"bsonType": "string", "minLength": 1},
                "name": {"bsonType": "string", "minLength": 1},
                "email": {"bsonType": "string", "minLength": 3},
                "password_hash": {"bsonType": "string", "minLength": 1},
                "role": {"enum": ["patient", "hospital_staff", "admin"]},
                "account_status": {"enum": ["active", "suspended"]},
                "route_history_consent": {"bsonType": "bool"},
            },
        }
    },
    "hospitals": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["hospital_id", "hospital_name", "location", "total_general_beds", "occupied_general_beds"],
            "properties": {
                "hospital_id": {"bsonType": "string", "minLength": 1},
                "hospital_name": {"bsonType": "string", "minLength": 1},
                "verification_status": {"enum": ["verified", "pending", "suspended"]},
                "operating_status": {"enum": ["operational", "limited", "closed"]},
                "staffed_patient_capacity": _NON_NEG_INT,
                "current_emergency_patients": _NON_NEG_INT,
                "total_general_beds": _NON_NEG_INT,
                "occupied_general_beds": _NON_NEG_INT,
                "available_general_beds": _NON_NEG_INT,
                "total_emergency_beds": _NON_NEG_INT,
                "occupied_emergency_beds": _NON_NEG_INT,
                "available_emergency_beds": _NON_NEG_INT,
                "emergency_available": {"bsonType": "bool"},
                "is_simulated": {"bsonType": "bool"},
                "version": {"bsonType": ["int", "long"], "minimum": 1},
                "location": {
                    "bsonType": "object",
                    "required": ["type", "coordinates"],
                    "properties": {
                        "type": {"enum": ["Point"]},
                        "coordinates": {
                            "bsonType": "array",
                            "minItems": 2,
                            "maxItems": 2,
                            "items": {"bsonType": ["double", "int", "long", "decimal"]},
                        },
                    },
                },
            },
        }
    },
    "departments": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["department_id", "hospital_id", "department_name", "department_status"],
            "properties": {
                "department_id": {"bsonType": "string", "minLength": 1},
                "hospital_id": {"bsonType": "string", "minLength": 1},
                "department_name": {"bsonType": "string", "minLength": 1},
                "available_services": {"bsonType": "array", "items": {"bsonType": "string"}},
                "department_status": {"enum": ["active", "limited", "closed"]},
            },
        }
    },
    "bed_inventory": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["inventory_id", "hospital_id", "bed_type", "total_beds", "occupied_beds", "available_beds", "version"],
            "properties": {
                "inventory_id": {"bsonType": "string", "minLength": 1},
                "hospital_id": {"bsonType": "string", "minLength": 1},
                "bed_type": {"enum": ["general", "emergency", "icu", "department"]},
                "total_beds": _NON_NEG_INT,
                "occupied_beds": _NON_NEG_INT,
                "available_beds": _NON_NEG_INT,
                "version": {"bsonType": ["int", "long"], "minimum": 1},
            },
        }
    },
    "hospital_status": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["hospital_id", "staffed_patient_capacity", "current_emergency_patients", "emergency_available", "version"],
            "properties": {
                "hospital_id": {"bsonType": "string", "minLength": 1},
                "staffed_patient_capacity": _NON_NEG_INT,
                "current_emergency_patients": _NON_NEG_INT,
                "emergency_available": {"bsonType": "bool"},
                "crowd_level": {"enum": ["low", "moderate", "high", "unknown"]},
                "operating_status": {"enum": ["operational", "limited", "closed"]},
                "version": {"bsonType": ["int", "long"], "minimum": 1},
            },
        }
    },
    "status_history": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["hospital_id"],
            "properties": {
                "hospital_id": {"bsonType": "string", "minLength": 1},
                "changed_by": {"bsonType": "string", "minLength": 1},
                "updated_by": {"bsonType": "string", "minLength": 1},
                "previous_values": {"bsonType": "object"},
                "updated_values": {"bsonType": "object"},
                "change_reason": {"bsonType": "string"},
            },
        }
    },
    "visits": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["visit_id", "patient_id", "hospital_id", "visit_status"],
            "properties": {
                "visit_id": {"bsonType": "string", "minLength": 1},
                "patient_id": {"bsonType": "string", "minLength": 1},
                "hospital_id": {"bsonType": "string", "minLength": 1},
                "need_type": {"enum": ["emergency", "general", "outpatient"]},
                "visit_status": {"enum": ["requested", "acknowledged", "cancelled", "completed"]},
            },
        }
    },
    "saved_hospitals": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["patient_id", "hospital_id", "created_at"],
            "properties": {
                "patient_id": {"bsonType": "string", "minLength": 1},
                "hospital_id": {"bsonType": "string", "minLength": 1},
                "created_at": {"bsonType": "date"},
            },
        }
    },
    "route_history": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["route_id", "user_id", "mode", "distance_km", "duration_minutes", "created_at"],
            "properties": {
                "route_id": {"bsonType": "string", "minLength": 1},
                "user_id": {"bsonType": "string", "minLength": 1},
                "mode": {"enum": ["driving", "walking", "cycling"]},
                "distance_km": {"bsonType": ["double", "int", "long", "decimal"], "minimum": 0},
                "duration_minutes": {"bsonType": ["double", "int", "long", "decimal"], "minimum": 0},
                "created_at": {"bsonType": "date"},
            },
        }
    },
    "notifications": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["notification_id", "recipient_id", "title", "message", "read", "created_at"],
            "properties": {
                "notification_id": {"bsonType": "string", "minLength": 1},
                "recipient_id": {"bsonType": "string", "minLength": 1},
                "title": {"bsonType": "string", "minLength": 1},
                "message": {"bsonType": "string", "minLength": 1},
                "read": {"bsonType": "bool"},
                "created_at": {"bsonType": "date"},
            },
        }
    },
}


def apply_schema_validators(db=None) -> dict:
    """Apply MongoDB $jsonSchema validators where supported; skip cleanly on mongomock."""
    db = db if db is not None else get_db()
    results = {}
    existing = set()
    try:
        existing = set(db.list_collection_names())
    except Exception:  # noqa: BLE001
        return {"skipped": "list_collection_names_unsupported"}

    for coll, validator in COLLECTION_VALIDATORS.items():
        try:
            if coll not in existing:
                db.create_collection(coll, validator=validator, validationLevel="moderate")
            else:
                db.command({"collMod": coll, "validator": validator, "validationLevel": "moderate"})
            results[coll] = "applied"
        except (OperationFailure, NotImplementedError, PyMongoError) as exc:
            log.info("Schema validator skipped for %s (%s)", coll, type(exc).__name__)
            results[coll] = f"skipped:{type(exc).__name__}"
    return results


def ensure_indexes(db=None) -> None:
    db = db if db is not None else get_db()

    # users
    db.users.create_index([("email", ASCENDING)], unique=True)
    db.users.create_index([("user_id", ASCENDING)], unique=True)
    db.users.create_index([("role", ASCENDING), ("account_status", ASCENDING)])

    # hospitals
    db.hospitals.create_index([("hospital_id", ASCENDING)], unique=True)
    db.hospitals.create_index([("location", GEOSPHERE)])
    db.hospitals.create_index([("operating_status", ASCENDING), ("verification_status", ASCENDING)])
    db.hospitals.create_index([("crowd_level", ASCENDING)])

    # departments
    db.departments.create_index([("department_id", ASCENDING)], unique=True)
    db.departments.create_index([("hospital_id", ASCENDING), ("department_name", ASCENDING)], unique=True)
    db.departments.create_index([("department_name", ASCENDING), ("department_status", ASCENDING)])

    # bed_inventory
    db.bed_inventory.create_index([("inventory_id", ASCENDING)], unique=True)
    db.bed_inventory.create_index(
        [("hospital_id", ASCENDING), ("department_id", ASCENDING), ("bed_type", ASCENDING)],
        unique=True,
    )

    # hospital_status
    db.hospital_status.create_index([("hospital_id", ASCENDING)], unique=True)
    db.hospital_status.create_index([("last_updated", DESCENDING)])

    # status_history
    db.status_history.create_index([("hospital_id", ASCENDING), ("updated_at", DESCENDING)])
    db.status_history.create_index([("updated_by", ASCENDING), ("updated_at", DESCENDING)])

    # visits
    db.visits.create_index([("visit_id", ASCENDING)], unique=True)
    db.visits.create_index([("patient_id", ASCENDING), ("created_at", DESCENDING)])
    db.visits.create_index([("hospital_id", ASCENDING), ("visit_status", ASCENDING), ("created_at", DESCENDING)])

    # saved_hospitals
    db.saved_hospitals.create_index([("patient_id", ASCENDING), ("hospital_id", ASCENDING)], unique=True)

    # route_history (with TTL retention)
    db.route_history.create_index([("route_id", ASCENDING)], unique=True)
    db.route_history.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])
    db.route_history.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)

    # notifications
    db.notifications.create_index([("notification_id", ASCENDING)], unique=True)
    db.notifications.create_index([("recipient_id", ASCENDING), ("read", ASCENDING), ("created_at", DESCENDING)])

    # revoked_tokens & system_settings
    db.revoked_tokens.create_index([("jti", ASCENDING)], unique=True)
    db.revoked_tokens.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)
    db.system_settings.create_index([("key", ASCENDING)], unique=True)


def require_transactions_enabled() -> bool:
    return os.getenv("REQUIRE_TRANSACTIONS", "false").strip().lower() == "true"


def supports_transactions(client=None) -> bool:
    """Detect whether the MongoDB deployment supports multi-document ACID transactions."""
    try:
        cli = client or get_client()
        info = cli.admin.command("hello")
        return bool(info.get("setName") or info.get("msg") == "isdbgrid")
    except Exception:  # noqa: BLE001
        return False


def run_with_transaction_or_fallback(
    db,
    fn: Callable[[Optional[Any]], Any],
    rollback_fn: Optional[Callable[[], None]] = None,
) -> Tuple[str, Any]:
    """Execute multi-collection write inside a MongoDB transaction when supported.

    When running against a replica set or sharded cluster, executes a real MongoDB ACID
    transaction (`session.with_transaction`) and aborts cleanly on failure without partial writes.
    When running against standalone MongoDB or mongomock (where multi-document transactions are
    unavailable):
      - If `REQUIRE_TRANSACTIONS=true`, raises TransactionRequiredError explicitly.
      - Otherwise executes with optimistic conditional updates and invokes `rollback_fn` on failure.
      - Compensating rollback is best-effort for standalone development and does not provide the
        same snapshot isolation or ACID guarantees as a MongoDB replica-set transaction.
    """
    client = getattr(db, "client", None)
    if client is not None and supports_transactions(client):
        try:
            with client.start_session() as session:
                result = session.with_transaction(lambda s: fn(s))
                return "mongodb_transaction", result
        except OperationFailure as exc:
            if getattr(exc, "code", None) == 20 and not require_transactions_enabled():
                log.warning("Transactions unsupported on server topology; using compensating fallback")
            else:
                raise
        except NotImplementedError as exc:
            if require_transactions_enabled():
                raise TransactionRequiredError("MongoDB driver/server does not support transactions.") from exc
            log.warning("Transactions not implemented (%s); using compensating fallback", exc)

    if require_transactions_enabled():
        raise TransactionRequiredError(
            "Multi-document transactions are required (REQUIRE_TRANSACTIONS=true), "
            "but the connected MongoDB deployment is not a replica set or sharded cluster."
        )

    try:
        result = fn(None)
        return "standalone_optimistic_fallback", result
    except Exception:
        if rollback_fn is not None:
            try:
                rollback_fn()
            except Exception as rb_exc:  # noqa: BLE001
                log.exception("Compensating rollback failed (%s); manual inspection may be required", type(rb_exc).__name__)
        raise


def ping() -> bool:
    try:
        get_client().admin.command("ping")
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("MongoDB ping failed: %s", type(exc).__name__)
        return False
