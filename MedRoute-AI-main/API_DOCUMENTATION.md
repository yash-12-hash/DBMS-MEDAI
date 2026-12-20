# MedRoute-AI — API Documentation

**Base URL:** `http://localhost:8000` (proxied via Vite at `/api` and `/ws` in development)  
**Auth Scheme:** Bearer JWT (`Authorization: Bearer <token>`)

All errors return JSON in FastAPI's structured format: `{"detail": "..."}` (or validation list).

---

## 1. Health & Metadata

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/health` | Public | Returns database connectivity, transaction mode (`replica_set` \| `standalone_fallback`), WebSocket client count, and `server_time`. |
| `GET` | `/api/departments` | Public | Lists active department names across the hospital network. |

---

## 2. Authentication & Profile

| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/api/auth/register` | Public (rate-limited) | Registers a `patient` account (`name`, `email`, `password` >= 8 chars, optional `phone`, `route_history_consent`). Returns `201` with JWT + sanitized `user`. |
| `POST` | `/api/auth/login` | Public (rate-limited) | Authenticates active user via bcrypt and issues HS256 JWT (`401` invalid credentials, `403` suspended account). |
| `POST` | `/api/auth/logout` | Bearer | Revokes the current JWT (`jti`) in `revoked_tokens`. |
| `GET` | `/api/auth/me` | Bearer | Returns the authenticated user's sanitized profile. |
| `PATCH` | `/api/auth/me` | Bearer | Updates `name`, `phone`, and `route_history_consent`. |

---

## 3. Hospital Discovery & Geospatial Recommendations

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/hospitals` | Public | Lists hospitals. Optional query params: `lat`, `lng`, `department`, `q`, `operating_status`, `emergency_available`, `min_beds`, `limit`. |
| `GET` | `/api/hospitals/nearby` | Public | MongoDB geospatial lookup (`$geoNear` / spherical distance) within `radius_km` (default `25`, max `200`). |
| `GET` | `/api/hospitals/{hospital_id}` | Public | Returns full hospital details plus normalized `department_details`. |
| `GET` | `/api/recommendations` | Public | Pre-filters nearby hospitals at DB level, excludes closed/outdated/unsuitable hospitals with explicit reasons, and ranks matches. Params: `lat`, `lng`, `need` (`emergency`\|`general`), `radius_km`, `department`, `min_beds`, `crowd_level`, `operating_status`, `q`. |

---

## 4. Integrated Road Navigation

### `GET /api/routes/capabilities`
- **Auth:** Public
- **Response (`200 OK`):** Returns configured routing `provider` (`osrm`), `supported_modes` (from `ROUTING_SUPPORTED_MODES`, defaults to `["driving"]`), and `alternatives_supported`.

### `GET /api/routes`
- **Auth:** Optional Bearer (rate-limited). If authenticated with `route_history_consent=true` and `save_history=true`, stores coarse origin + destination summary in `route_history`.
- **Query Params:**
  - `origin_lat`, `origin_lng`, `dest_lat`, `dest_lng` (required)
  - `mode`: `driving` (default) | `walking` | `cycling`
  - `alternatives`: boolean (default `true`)
  - `hospital_id`: optional string
- **Response (`200 OK`):**
  - `status`: `"ok"`
  - `provider`: `{ "name": "osrm", "mode_profile": "...", "disclaimer": "..." }`
  - `primary_route`: `{ "route_index": 0, "geometry": GeoJSON LineString, "distance_meters", "distance_km", "duration_seconds", "duration_minutes", "summary", "steps": [...] }`
  - `alternatives`: array of alternative routes
  - `routes`: array containing primary + alternatives
- **Errors:** `422` (invalid coordinates or unroutable points), `502`/`504` (routing provider unreachable or timed out; **never returns a fabricated straight-line route**).

---

## 5. Patient Workspace (`role = patient` or user-scoped)

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/patient/saved-hospitals` | Patient | Lists saved hospitals joined with live serialized hospital data. |
| `POST` | `/api/patient/saved-hospitals` | Patient | Bookmarks a hospital (`hospital_id`, optional `label`). |
| `DELETE` | `/api/patient/saved-hospitals/{hospital_id}` | Patient | Removes a bookmark. |
| `GET` | `/api/patient/route-history` | Patient | Lists saved route searches for the authenticated patient. |
| `DELETE` | `/api/patient/route-history` | Patient | Clears all route history for the patient. |
| `DELETE` | `/api/patient/route-history/{route_id}` | Patient | Deletes a single route history item. |
| `GET` | `/api/visits` | Patient / Staff / Admin | Lists visits scoped by role (patients see only their own; staff see their hospital's). |
| `POST` | `/api/visits` | Patient | Creates an arrival/visit request (`hospital_id`, `department_id`, `need_type`, `note`) and notifies hospital staff. |
| `PATCH` | `/api/visits/{visit_id}` | Patient / Staff / Admin | Updates `visit_status` (`requested` -> `acknowledged`\|`cancelled`; `acknowledged` -> `completed`\|`cancelled`). Patients may only cancel their own. |
| `GET` | `/api/notifications` | Bearer | Lists notifications for the current user plus `unread_count`. |
| `PATCH` | `/api/notifications/{notification_id}/read` | Bearer | Marks one notification read. |
| `POST` | `/api/notifications/read-all` | Bearer | Marks all notifications read. |

---

## 6. Hospital Staff Workspace (`role = hospital_staff`, scoped to `authorized_hospital_id`)

| Method | Path | Auth | Description |
|---|---|---|---|
| `PATCH` | `/api/hospitals/{hospital_id}/status` | Staff (own hospital) | Atomically updates ED counts, bed totals/occupied, `emergency_available`, `operating_status`, syncs `hospital_status` + `bed_inventory`, writes `status_history`, and broadcasts over `/ws/hospitals`. Checks `expected_version` (`409` on conflict, `422` on `occupied > total`). |
| `PATCH` | `/api/staff/hospitals/{hospital_id}/profile` | Staff (own hospital) | Updates name, address, facility type, contact info, operating status with `expected_version` lock. |
| `GET` | `/api/staff/hospitals/{hospital_id}/departments` | Staff (own hospital) | Lists departments and their bed allocations. |
| `POST` | `/api/staff/hospitals/{hospital_id}/departments` | Staff (own hospital) | Creates a department and initial bed inventory row. |
| `PATCH` | `/api/staff/hospitals/{hospital_id}/departments/{department_id}` | Staff (own hospital) | Updates department name, services, or status (`active \| limited \| closed`). |
| `GET` | `/api/staff/hospitals/{hospital_id}/beds` | Staff (own hospital) | Lists all `bed_inventory` pools for the hospital. |
| `PATCH` | `/api/staff/hospitals/{hospital_id}/beds/{inventory_id}` | Staff (own hospital) | Updates `total_beds` / `occupied_beds` with `expected_version` (`409` on conflict), syncs aggregate counters, logs history, and broadcasts. |
| `GET` | `/api/staff/hospitals/{hospital_id}/status-history` | Staff (own hospital) | Lists recent audit entries for the hospital. |
| `GET` | `/api/staff/hospitals/{hospital_id}/team` | Staff (own hospital) | Lists staff users assigned to the hospital. |

---

## 7. Administrator Workspace & Analytics (`role = admin`)

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/admin/hospitals` | Admin | Lists all registered hospitals. |
| `POST` | `/api/admin/hospitals` | Admin | Registers a new hospital and initializes normalized collections. |
| `PATCH` | `/api/admin/hospitals/{hospital_id}/verify` | Admin | Updates `verification_status` (`verified \| pending \| suspended`) and `operating_status`. |
| `GET` | `/api/admin/users` | Admin | Lists users (filterable by `role`, `account_status`). |
| `POST` | `/api/admin/users` | Admin | Creates a user (patient, staff assigned to hospital, or admin). |
| `PATCH` | `/api/admin/users/{user_id}` | Admin | Updates `role`, `account_status`, or `authorized_hospital_id`. |
| `GET` | `/api/admin/audit-logs` | Admin | Paginated `status_history` inspection with `hospital_id`, `changed_by`, `start_date`, `end_date`. |
| `GET` | `/api/admin/settings` | Admin | Reads `system_settings`. |
| `PATCH` | `/api/admin/settings` | Admin | Updates `stale_after_minutes`, `default_radius_km`, `route_history_retention_days`, `emergency_number`. |
| `GET` | `/api/admin/analytics` | Admin | Returns live network summary, bed capacity, department availability, crowd distribution, and date-filtered historical trends (`status_history`, `visits`, `route_history`) with `data_provenance`. |

---

## 8. WebSockets

- **`WS /ws/hospitals`**: Public live availability stream. Sends `{"type": "snapshot", "hospitals": [...]}` on connect and `{"type": "hospital_update", "hospital": {...}}` on every availability/status change. Supports `"ping"` -> `"pong"` and `"snapshot"`. Contains zero patient data.
- **`WS /ws/notifications?token=<jwt>`**: Authenticated user-scoped notification stream (rejects unauthenticated/suspended connections with close code `1008`). Delivers `{"type": "notification", "event_id": "...", "notification": {...}}` exclusively to the intended recipient.
