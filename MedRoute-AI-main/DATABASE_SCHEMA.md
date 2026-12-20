# MedRoute-AI — Database Schema & Architecture (`medroute_db`)

**Database Engine:** MongoDB (PyMongo)  
**Design Goals:** Normalized healthcare operations data, geospatial pre-filtering (`2dsphere`), optimistic concurrency control (`version`), auditable status history, privacy-minimized patient route history, and runtime-detected ACID transactions with documented standalone fallback.

---

## 1. Entity-Relationship Diagram

```mermaid
erDiagram
    USERS ||--o{ SAVED_HOSPITALS : saves
    USERS ||--o{ ROUTE_HISTORY : searches
    USERS ||--o{ VISITS : requests
    USERS ||--o{ NOTIFICATIONS : receives
    USERS ||--o{ STATUS_HISTORY : authors

    HOSPITALS ||--o{ DEPARTMENTS : contains
    HOSPITALS ||--o{ BED_INVENTORY : tracks
    HOSPITALS ||--|| HOSPITAL_STATUS : current_state
    HOSPITALS ||--o{ STATUS_HISTORY : logs
    HOSPITALS ||--o{ VISITS : receives
    HOSPITALS ||--o{ SAVED_HOSPITALS : bookmarked_in

    DEPARTMENTS ||--o{ BED_INVENTORY : allocates
    DEPARTMENTS ||--o{ VISITS : targeted_by
```

---

## 2. Collections & Schemas

### 2.1 `users`
Stores patients, hospital staff, and administrators. Plaintext passwords are never stored; `bcrypt` hashes are kept in `password_hash` and excluded from all API projections.
- **Fields:** `user_id` (unique string), `name`, `email` (unique lowercase), `password_hash`, `role` (`patient | hospital_staff | admin`), `authorized_hospital_id` (nullable string), `phone` (optional), `account_status` (`active | suspended`), `route_history_consent` (boolean), `created_at`, `updated_at`.
- **Indexes:** `email` (unique), `user_id` (unique), `(role, account_status)`.

### 2.2 `hospitals`
Core facility directory, geospatial coordinates, verification/operating status, and current aggregated bed/ED counters.
- **Fields:** `hospital_id` (unique), `hospital_name`, `address`, `facility_type`, `departments` (active names cache), `location` (GeoJSON `{ "type": "Point", "coordinates": [lng, lat] }`), `contact_info` (`phone`, `email`), `verification_status` (`verified | pending | suspended`), `operating_status` (`operational | limited | closed`), `staffed_patient_capacity`, `current_emergency_patients`, `total_general_beds`, `occupied_general_beds`, `available_general_beds`, `total_emergency_beds`, `occupied_emergency_beds`, `available_emergency_beds`, `emergency_available`, `crowd_index`, `crowd_level`, `version` (int >= 1), `last_updated`, `created_at`, `updated_at`, `is_simulated` (boolean).
- **Indexes:** `hospital_id` (unique), `location` (`2dsphere`), `(operating_status, verification_status)`, `crowd_level`.

### 2.3 `departments`
Normalized medical departments per hospital.
- **Fields:** `department_id` (unique), `hospital_id`, `department_name`, `available_services` (array of strings), `department_status` (`active | limited | closed`), `is_simulated`, `created_at`, `updated_at`.
- **Indexes:** `department_id` (unique), `(hospital_id, department_name)` (unique), `(department_name, department_status)`.

### 2.4 `bed_inventory`
Tracks general, emergency, and department-level bed pools with optimistic concurrency.
- **Invariant enforced at application + validation layers:** `available_beds = total_beds - occupied_beds` and `0 <= occupied_beds <= total_beds`.
- **Fields:** `inventory_id` (unique), `hospital_id`, `department_id` (nullable), `bed_type` (`general | emergency | icu | department`), `total_beds`, `occupied_beds`, `available_beds`, `last_updated`, `version` (int >= 1).
- **Indexes:** `inventory_id` (unique), `(hospital_id, department_id, bed_type)` (unique).

### 2.5 `hospital_status`
Normalized operational and emergency crowd state per hospital.
- **Fields:** `hospital_id` (unique), `staffed_patient_capacity`, `current_emergency_patients`, `emergency_available`, `crowd_index`, `crowd_level`, `operating_status`, `last_updated`, `version`.
- **Indexes:** `hospital_id` (unique), `last_updated` (desc).

### 2.6 `status_history`
Immutable audit trail written on every hospital status, profile, department, bed inventory, or verification change.
- **Fields:** `hospital_id`, `changed_by` (and legacy alias `updated_by`), `previous_values`, `updated_values`, `timestamp`, `change_reason`, `is_simulated`.
- **Indexes:** `(hospital_id, updated_at DESC)`, `(updated_by, updated_at DESC)`.

### 2.7 `visits`
Patient-submitted arrival/visit requests (explicitly NOT confirmed medical appointments or guaranteed admission).
- **State machine:** `requested -> acknowledged | cancelled`; `acknowledged -> completed | cancelled`.
- **Fields:** `visit_id` (unique), `patient_id`, `patient_name`, `hospital_id`, `department_id` (nullable), `department_name`, `need_type` (`emergency | general | outpatient`), `note`, `visit_status`, `staff_note`, `handled_by`, `created_at`, `updated_at`.
- **Indexes:** `visit_id` (unique), `(patient_id, created_at DESC)`, `(hospital_id, visit_status, created_at DESC)`.

### 2.8 `saved_hospitals`
Patient bookmarks.
- **Fields:** `patient_id`, `hospital_id`, `label`, `created_at`.
- **Indexes:** `(patient_id, hospital_id)` (unique).

### 2.9 `route_history`
Opt-in patient route history with privacy minimization and automatic TTL expiry.
- **Privacy minimization:** Only persisted when `user.route_history_consent == true`. Origin coordinates are rounded to 2 decimal places (`~1.1 km` precision) and documents expire automatically via MongoDB TTL index.
- **Fields:** `route_id` (unique), `user_id`, `hospital_id`, `hospital_name`, `approx_origin` (`lat`, `lng`), `destination`, `mode`, `distance_km`, `duration_minutes`, `created_at`, `expires_at`.
- **Indexes:** `route_id` (unique), `(user_id, created_at DESC)`, `expires_at` (TTL `expireAfterSeconds=0`).

### 2.10 `notifications`
User-scoped real-time notifications for patients and hospital staff.
- **Fields:** `notification_id` (unique), `recipient_id`, `title`, `message`, `kind`, `related_id`, `read` (boolean), `created_at`.
- **Indexes:** `notification_id` (unique), `(recipient_id, read, created_at DESC)`.

### 2.11 `revoked_tokens` & `system_settings`
- `revoked_tokens`: `jti` (unique), `expires_at` (TTL `expireAfterSeconds=0`), `revoked_at`.
- `system_settings`: `key` (unique `"global"`), `stale_after_minutes`, `default_radius_km`, `route_history_retention_days`, `emergency_number`, `updated_at`, `updated_by`.

---

## 3. Transactions, Concurrency Control & Schema Validation

### 3.1 Multi-Document Transactions vs. Standalone Fallback
- `backend/database.py` calls `client.admin.command("hello")` to check for a MongoDB replica set (`setName`) or sharded cluster (`msg == "isdbgrid"`).
- **When supported (Replica Set / Atlas):** `run_with_transaction_or_fallback()` wraps updates across `hospitals`, `hospital_status`, `bed_inventory`, and `status_history` inside `session.with_transaction(...)`.
- **When unsupported (Standalone `mongod` / `mongomock`):**
  - If `REQUIRE_TRANSACTIONS=true`, raises `TransactionRequiredError` -> HTTP `503` explicitly refusing non-transactional partial risk.
  - Otherwise executes atomic conditional `find_one_and_update` checks with a compensating rollback handler across `hospitals`, `departments`, `bed_inventory`, `hospital_status`, and `status_history`, and reports `"transactions": "standalone_fallback"` on `GET /api/health`.
- **Operations wrapped in transactions/fallback:** Hospital registration (`POST /api/admin/hospitals`), hospital verification (`PATCH /api/admin/hospitals/{id}/verify`), hospital status updates (`PATCH /api/hospitals/{id}/status`), hospital profile updates (`PATCH /api/staff/hospitals/{id}/profile`), department creation/updates, and bed inventory updates (`PATCH /api/staff/hospitals/{id}/beds/{inventory_id}`). Independent single-document operations (`save_hospital`, `mark_notification_read`, `update_me`, `admin_update_settings`) do not use unnecessary transactions.
- **Production recommendation:** Run MongoDB with `--replSet rs0` (see `README.md`) to enable full multi-document ACID transactions.

### 3.2 Optimistic Concurrency Control
- `hospitals`, `hospital_status`, and `bed_inventory` maintain an integer `version` field starting at `1`.
- Updates pass `expected_version` and execute `find_one_and_update({"hospital_id": ..., "version": current_version}, {"$set": {..., "version": current_version + 1}})`.
- Concurrent or stale writes fail immediately with **HTTP 409 Conflict** rather than silently overwriting another staff member's changes.

### 3.3 MongoDB `$jsonSchema` Validation
- `apply_schema_validators(db)` configures `moderate` `$jsonSchema` validators across all **10 core domain collections** (`users`, `hospitals`, `departments`, `bed_inventory`, `hospital_status`, `status_history`, `visits`, `saved_hospitals`, `route_history`, `notifications`) when supported by MongoDB, enforcing required fields, BSON types, status/role enums, GeoJSON Point coordinates, and non-negative numeric bounds (`0..100000`).
- **Intentionally unvalidated utility collections:**
  - `revoked_tokens`: lightweight TTL token blacklist containing only `jti`, `expires_at`, and `revoked_at` (already constrained by unique index on `jti` and TTL index on `expires_at`).
  - `system_settings`: flexible key-value configuration document (`key: "global"`) validated at the API layer by `AdminSettingsUpdateRequest` so new operational keys can be introduced without requiring collection `collMod` migrations.
- Cross-field bed invariants (`occupied_beds <= total_beds`) are enforced cleanly at both the frontend form layer and the backend Pydantic / `validate_status()` layer.
