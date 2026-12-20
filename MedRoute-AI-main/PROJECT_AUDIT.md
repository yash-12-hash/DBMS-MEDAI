# MedRoute-AI — Phase 0 Project Audit

**Audit Date:** 2026-12-20  
**Scope:** Complete inspection of backend, frontend, database layer, tests, environment, and documentation in `d:\CP\DBMS-MEDAI\MedRoute-AI-main`.

---

## 1. Existing Architecture

### 1.1 High-Level Stack
- **Frontend:** React `18.3.1`, Vite `5.4.11`, Tailwind CSS `3.4.17`, Leaflet `1.9.4`.
- **Backend:** Python `3.12.8`, FastAPI (`>=0.115,<1.0`), Uvicorn (`>=0.30`), PyMongo (`>=4.8`), PyJWT (`>=2.8`), bcrypt (`>=4.1`), python-dotenv (`>=1.0`).
- **Database:** MongoDB (`DB_NAME=medroute_db`, `MONGODB_URI=mongodb://localhost:27017` in `.env`).
- **Real-time Layer:** FastAPI native WebSocket endpoint `/ws/hospitals` managed by `ConnectionManager` in `backend/websocket_manager.py`, consumed by `frontend/src/services/websocket.js` and `frontend/src/hooks/useLiveHospitals.js`.
- **Dev Proxy:** `frontend/vite.config.js` proxies `/api` and `/ws` to `VITE_BACKEND_URL` (default `http://localhost:8000`).

### 1.2 Directory & File Inventory
- **Backend (`backend/`):**
  - `main.py` — FastAPI app, lifespan index setup, CORS, exception handlers, auth dependency, REST endpoints, WebSocket handler.
  - `database.py` — Singleton `MongoClient`, `get_db()`, `ensure_indexes()`, `ping()`.
  - `models.py` — Pydantic request models (`LoginRequest`, `StatusUpdate`), `validate_status()`, `compute_crowd_index()`, `classify_crowd()`, `derive()`, `serialize_hospital()`.
  - `ranking.py` — `haversine_km()`, `rank_hospitals()` with hard exclusion filters and weighted scoring (`emergency` and `general`).
  - `seed_data.py` — Seeds 5 simulated Pune hospitals (`H001`–`H005`) and 5 staff accounts (`staff.a@example.com`–`staff.e@example.com`).
  - `websocket_manager.py` — `ConnectionManager` set of active `WebSocket` connections and async broadcast.
  - `tests/conftest.py`, `tests/test_api.py`, `tests/test_logic.py` — Pytest unit and API integration tests using `mongomock`.
- **Frontend (`frontend/src/`):**
  - `App.jsx` — Path-prefix switch (`window.location.pathname.startsWith('/staff')`) rendering either `HospitalDashboard` or `PatientPortal`.
  - `pages/PatientPortal.jsx` — Map, location controls, recommendation card, search/crowd/emergency filters, hospital list.
  - `pages/HospitalDashboard.jsx` — Staff login (sessionStorage token), hospital selector, numeric capacity/bed form, live preview, publish button.
  - `components/HospitalMap.jsx` — Leaflet map, OSM tile layer, SVG markers, optional 700m crowd circles, user marker, straight dashed preview line.
  - `components/HospitalCard.jsx` — Hospital metrics card with external `Navigate` link.
  - `components/CrowdIndicator.jsx` — Crowd pill badge and map `Legend`.
  - `components/ConnectionBadge.jsx`, `components/Logo.jsx` — Status indicator and SVG mark.
  - `hooks/useLiveHospitals.js` — Initial REST fetch + WebSocket state merge + `useNow` 15s freshness tick.
  - `services/api.js`, `services/websocket.js` — Fetch wrapper and reconnecting WebSocket client.
  - `utils.js` — `LEVEL_META`, `DEMO_LOCATIONS`, `haversineKm`, `estimateEtaMinutes`, `isOutdated`, `displayLevel`, `timeAgo`, `navUrl`, `popupHtml`.

---

## 2. Existing Working Features

1. **Hospital Feed & Geospatial Nearby Lookup:**
   - `GET /api/health` checks MongoDB `ping()` and reports WebSocket client count.
   - `GET /api/hospitals` returns all hospitals, optionally sorted by straight-line `distance_km`.
   - `GET /api/hospitals/nearby` uses MongoDB `$nearSphere` with `2dsphere` index on `location`.
   - `GET /api/hospitals/{hospital_id}` retrieves a single hospital.
2. **Hospital Staff Authentication & Update Flow:**
   - `POST /api/auth/login` verifies bcrypt hashes and issues HS256 JWTs (`sub`, `exp`).
   - `PATCH /api/hospitals/{hospital_id}/status` enforces `authorized_hospital_id == hospital_id` (403 otherwise) and validates bed invariants (`occupied <= total`).
   - Recalculates `available_general_beds`, `available_emergency_beds`, `crowd_index`, `crowd_level`, and updates `last_updated`.
   - Writes an audit entry to `status_history` with `previous_status`, `updated_status`, `updated_at`, `updated_by`.
3. **Data Freshness & Simulated Data Transparency:**
   - Hospitals older than `STALE_AFTER_MINUTES` (30 min default) serialize with `data_status: "outdated"` and `display_crowd_level: "unknown"`, render grey on the map, and are excluded from recommendations.
   - `is_simulated: True` is stored and surfaced in cards/popups alongside medical disclaimers and `Emergency 112`.
4. **Transparent Rule-Based Recommendation (`backend/ranking.py`):**
   - Separates hard exclusion filtering (outdated, outside radius, emergency unavailable, 0 free beds, missing crowd index) from weighted scoring (`distance`, `beds`, `crowd`, `freshness`, `emergency_service`).
   - Returns plain-language `explanation` per ranked hospital and `reason` per excluded hospital.
5. **Real-Time WebSocket Sync:**
   - Sends full `snapshot` on connection/reconnection and `hospital_update` on status patches.
   - Frontend `websocket.js` implements exponential backoff with jitter, `ping`/`pong` heartbeat, and `online`/`offline` listeners.
6. **Existing Test Suite:**
   - `test_logic.py` and `test_api.py` cover crowd thresholds, bed validation, Haversine sanity, ranking exclusions, auth 401/403, 422 validation, WebSocket broadcast, and outdated re-publish.

---

## 3. Identified Problems & Gaps

### 3.1 Critical External Navigation Issue (Primary Feature Gap)
- **`frontend/src/utils.js` (`navUrl`):** Hardcodes an external redirect:
  `https://www.openstreetmap.org/directions?engine=fossgis_osrm_car&route=...`
- **`frontend/src/components/HospitalCard.jsx` (lines 103–110):** The primary "Navigate" action is an `<a href={navUrl(h, origin)} target="_blank" rel="noopener noreferrer">` that forces the user out of MedRoute-AI onto OpenStreetMap.
- **`frontend/src/utils.js` (`popupHtml`, line 77):** Map marker popups also embed `<a href="${navUrl(h, origin)}" target="_blank">` as the primary "Navigate" action.
- **Fake ETA & Straight-Line Preview:** `estimateEtaMinutes(km)` in `utils.js` uses a fixed `22 km/h` straight-line estimate, and `HospitalMap.jsx` (lines 126–137) only renders a straight dashed line (`L.polyline([[location.lat, location.lng], [target.lat, target.lng]])`) instead of actual road geometry.
- **No Backend Routing Service:** No `/api/routes` endpoint, no OSRM/routing provider integration, no turn-by-turn steps, no alternative routes, and no routing error/retry state.

### 3.2 Partially Implemented / Incomplete Features
- **Departments:** Stored only as a flat string array (`departments: ["Trauma", ...]`) in `hospitals`. No `departments` collection, no per-department bed inventory or status, and `/api/recommendations` does not accept or evaluate a requested `department` (e.g., Cardiology vs. Orthopaedics).
- **Roles & Workspaces:** Only `hospital_staff` users exist. Missing `patient` and `admin` roles, registration, profile management, saved hospitals, route/search history, visit requests, notifications, hospital staff management of departments/visits/history, and admin verification/user/analytics/audit consoles.
- **Status History:** `status_history` is inserted on `PATCH /api/hospitals/{id}/status`, but **no API endpoint or UI** exposes it.
- **Analytics:** Only 4 basic summary numbers exist at the top of `PatientPortal.jsx`. No time-series trends, occupancy/crowd/department charts, search statistics, or date-range filtering.

### 3.3 Broken or Environment-Misaligned Items
- **Virtualenv vs. System Python Mismatch:** `.venv` has runtime packages (`fastapi`, `pymongo`, `bcrypt`, `PyJWT`, `uvicorn`, `websockets`) but lacks `pytest`, `httpx`, and `mongomock`. System Python has `pytest` and `httpx` but lacks `pymongo` and `bcrypt`. `requirements.txt` omits `httpx` (needed both for backend routing HTTP calls and tests).
- **MongoDB Connectivity in Workspace:** No `mongod` instance is currently running on `localhost:27017` (connection times out after 1.5s); Docker is installed on the machine.

### 3.4 Database Design Weaknesses
- **Missing Core Collections:** Only `hospitals`, `users`, `status_history` exist. Missing `departments`, `bed_inventory`, `hospital_status`, `visits`, `saved_hospitals`, `route_history`, `notifications`, and `system_settings` / `revoked_tokens`.
- **No Schema Validation:** Collections are created without MongoDB `$jsonSchema` validators.
- **No Concurrency Control:** `apply_status_update()` in `backend/main.py` performs read-then-`update_one({"hospital_id": hospital_id})` without a `version` field or atomic conditional update. Concurrent staff updates can silently overwrite each other.
- **No Transaction Management:** `db.hospitals.update_one(...)` and `db.status_history.insert_one(...)` execute outside a MongoDB session/transaction, risking partial writes if the second operation fails. No replica-set capability detection or fallback compensation strategy exists.
- **Missing Indexes:** No indexes for `departments`, `bed_inventory`, `hospital_status`, `visits`, `saved_hospitals`, `route_history`, `notifications`, or hospital `verification_status`/`operating_status`.

### 3.5 Performance Bottlenecks
- **DB-to-Python Over-Fetching:** `GET /api/recommendations` calls `load_hospitals()`, fetching the entire `hospitals` collection and computing Haversine distances in Python rather than using MongoDB `$geoNear` to filter within `radius_km` at the database level first.
- **Unbounded Queries:** `GET /api/hospitals` has no pagination/limit.
- **Unnecessary Map Popup Rewrites:** `HospitalMap.jsx` calls `mk.getPopup().setContent(html)` for every hospital on every 15-second `now` tick, even when a hospital's data hasn't changed (which can disturb open popups).

### 3.6 Security Vulnerabilities
- **Unauthenticated WebSocket:** `/ws/hospitals` accepts any client without auth; while public availability broadcasts are public, user-specific notifications and staff alerts must not be leaked over an unauthenticated broadcast channel.
- **No Logout / Token Revocation:** JWTs stay valid for `JWT_EXPIRE_MINUTES` (480 min) with no logout revocation mechanism.
- **No Account Status Enforcement:** `users` documents have no `account_status` (`active`/`suspended`), so suspended accounts cannot be blocked in `current_user()`.
- **No Rate Limiting:** Login, registration, and route proxy endpoints have no rate limiting.
- **Weak `.env` Secret & Broad CORS Methods:** Current local `.env` has a weak placeholder `JWT_SECRET`; `CORS` only allows `GET, POST, PATCH` (needs `PUT, DELETE` when patient/admin endpoints are added, while keeping origins restricted).

### 3.7 Frontend Usability & Navigation Problems
- **No Multi-Role Navigation Shell:** `App.jsx` only switches `/` vs `/staff` via `window.location.pathname`. Links like `<a href="/staff">` trigger full page reloads, dropping state.
- **Missing Filters:** `PatientPortal.jsx` lacks department filter, minimum available beds filter, distance radius selector, and operational status filter.
- **No Route UI:** No route summary card (road distance, road ETA, provider badge), no alternative route selector, no turn-by-turn instruction drawer/panel, and no routing loading/error/retry states.
- **Missing Confirmation Dialogs:** Critical actions (publishing emergency-off, deleting saved hospitals, admin user/hospital status changes) lack confirmation prompts.

### 3.8 Missing API Endpoints
- **Routing:** `GET /api/routes` (road route + alternatives + turn-by-turn instructions), `GET/POST/DELETE /api/patient/route-history`.
- **Auth & Profile:** `POST /api/auth/register`, `POST /api/auth/logout`, `GET /api/auth/me`, `PATCH /api/auth/me`.
- **Departments & Beds:** `GET/POST/PATCH /api/hospitals/{id}/departments`, `GET/PATCH /api/hospitals/{id}/beds`.
- **History:** `GET /api/hospitals/{id}/status-history`.
- **Patient Workspace:** `GET/POST/DELETE /api/patient/saved-hospitals`, `GET/POST/PATCH /api/visits`, `GET/PATCH /api/notifications`.
- **Admin Workspace:** `GET/POST/PATCH /api/admin/hospitals`, `PATCH /api/admin/hospitals/{id}/verify`, `GET/PATCH /api/admin/users`, `GET /api/admin/audit-logs`, `GET /api/admin/analytics`, `GET/PATCH /api/admin/settings`.

---

## 4. Proposed Improvements

1. **Integrated Road Navigation (`GET /api/routes` + Leaflet GeoJSON + Turn-by-Turn Panel):**
   - Configurable routing provider via env vars (`ROUTING_PROVIDER=osrm`, `OSRM_BASE_URL`, `ROUTING_TIMEOUT_SECONDS`).
   - Pluggable provider abstraction (`backend/routing_service.py`) returning GeoJSON coordinates, road distance (km/m), duration (min/s), turn-by-turn steps, alternative routes, status, and provider metadata.
   - Frontend renders GeoJSON road polylines (selected + faint alternatives), start/destination markers, distance/ETA, instruction list, loading/error/retry states, and removes mandatory external `openstreetmap.org` redirects from cards and popups.
2. **Normalized + Backwards-Compatible MongoDB DBMS Layer:**
   - Implement all 10 collections (`users`, `hospitals`, `departments`, `bed_inventory`, `hospital_status`, `status_history`, `visits`, `saved_hospitals`, `route_history`, `notifications`) plus `revoked_tokens` and `system_settings`.
   - Maintain backward-compatible fields/projections on `GET /api/hospitals` and `/ws/hospitals` so existing API consumers and tests keep working seamlessly while normalized collections power departments, bed inventory, optimistic locking (`version`), transactions/fallback, and analytics.
   - Add MongoDB `$jsonSchema` collection validators (applied safely when supported by the server; skipped cleanly on `mongomock` with warning).
   - Detect replica set support at runtime (`hello` / `isMaster`) for multi-document transactions, with atomic single-doc conditional update + compensating rollback/audit consistency fallback for standalone MongoDB.
3. **Department-Aware Discovery & Geospatial Recommendations:**
   - Use MongoDB `$geoNear` to pre-filter nearby operational/verified hospitals before ranking.
   - Add department filtering and department-availability hard checks so a hospital without the requested active department is excluded/flagged with a clear reason.
   - Add filters for hospital name, department, min available beds, emergency availability, radius, crowd level, and operational status.
4. **Complete Patient, Hospital Staff, and Administrator Workspaces:**
   - Client-side navigation with role-gated tabs/routes, clean Tailwind medical UI, Recharts analytics (grounded solely in real DB records with empty states), confirmation dialogs, and authenticated user-scoped WebSocket notifications alongside the public hospital feed.

---

## 5. Files to Modify & Create

### Files to Modify
- `requirements.txt` — Add `httpx` (and document/include test deps or `requirements-dev.txt`).
- `.env.example` — Document new routing, rate-limit, retention, and replica-set/transaction env vars (no secrets).
- `backend/database.py` — Index creation for all collections, schema validators, replica-set transaction helper + fallback.
- `backend/models.py` — Models and validation for auth/users, hospitals, departments, bed inventory (with `version`), status updates, visits, saved hospitals, route history, notifications, admin settings.
- `backend/ranking.py` — Department-aware filtering, operational status filtering, transparent explanation factors.
- `backend/seed_data.py` — Idempotent/safe seeding and migration helper for all 10 collections, demo patient, staff, and admin accounts.
- `backend/websocket_manager.py` — Support public hospital channel + authenticated user/hospital-scoped notification channels.
- `backend/main.py` — Register modular routers, rate limiting, token revocation, `/api/routes`, geospatial `$geoNear` recommendations, WebSocket auth/channels.
- `frontend/package.json` — Add `recharts` (for analytics) and `vitest` + `@testing-library/react` + `@testing-library/jest-dom` + `jsdom` (for frontend tests), plus `lucide-react` if helpful (or lightweight inline SVGs to avoid unnecessary deps).
- `frontend/index.html` — Update title to `MedRoute-AI — Hospital Discovery & Navigation`.
- `frontend/src/App.jsx` — Role-aware workspace router and auth context.
- `frontend/src/utils.js` — Remove mandatory external `navUrl` primary redirect, remove hardcoded 22 km/h straight-line ETA as road ETA, clean popup callback hooks.
- `frontend/src/services/api.js` — Endpoints for routing, auth, patient, staff, admin, analytics.
- `frontend/src/services/websocket.js` — Authenticated notification socket / deduplicated event handling.
- `frontend/src/components/HospitalMap.jsx` — Render GeoJSON road routes, alternative routes, start/end pins, click-to-route popup button.
- `frontend/src/components/HospitalCard.jsx` — Replace external `Navigate` link with in-app `Route Here` / `Save` / `Request Visit` actions.
- `frontend/src/pages/PatientPortal.jsx` — Integrated navigation panel, department/bed/radius/status filters, patient workspace views.
- `frontend/src/pages/HospitalDashboard.jsx` — Complete staff workspace (profile, departments, bed inventory with version conflict handling, availability, visits, status history).
- `README.md` — Accurate setup, replica set notes, roles, routing config, testing.

### New Files Required
- **Backend:**
  - `backend/routing_service.py` — Provider-agnostic routing layer (`OSRMProvider`, error handling, step formatting).
  - `backend/auth.py` — Password hashing, JWT issue/verify/revoke, RBAC dependencies (`require_patient`, `require_staff`, `require_admin`), rate limiter.
  - `backend/migrations.py` — Safe non-destructive migration script converting legacy `hospitals` docs into normalized collections.
  - `backend/routers/` (`patient.py`, `staff.py`, `admin.py`, `routes.py`, `analytics.py`) — Clean separation of endpoints.
  - `backend/tests/test_routing.py`, `backend/tests/test_db_concurrency.py`, `backend/tests/test_workspaces.py`, `backend/tests/test_security.py`.
- **Frontend:**
  - `frontend/src/context/AuthContext.jsx` — Auth state, role helpers, logout.
  - `frontend/src/components/AppShell.jsx` — Role-based navigation bar/sidebar, emergency 112 banner, notifications badge.
  - `frontend/src/components/RoutePanel.jsx` — Distance, road ETA, alternative routes selector, turn-by-turn instructions, loading/error/retry.
  - `frontend/src/components/ConfirmDialog.jsx` — Reusable confirmation modal.
  - `frontend/src/pages/AuthPage.jsx` — Login & Patient registration.
  - `frontend/src/pages/PatientWorkspace.jsx` — Saved hospitals, My Visits, Notifications, Route/Search History, Profile.
  - `frontend/src/pages/AdminDashboard.jsx` — Overview, Hospitals & Verification, Users & Staff, Analytics (Recharts), Audit Logs, Settings.
  - `frontend/src/__tests__/` — Vitest frontend unit/integration tests.
- **Docs:**
  - `PROJECT_AUDIT.md`, `IMPLEMENTATION_PLAN.md`, `DATABASE_SCHEMA.md`, `API_DOCUMENTATION.md`, `TEST_REPORT.md`.

---

## 6. Database Migration Requirements

1. **Preserve Existing Data:** Existing `hospitals`, `users`, and `status_history` documents in a live database must NOT be wiped by migrations.
2. **Idempotent Migration (`backend/migrations.py`):**
   - Backfill missing fields on existing `users` (`role`, `account_status: "active"`, `created_at`, `updated_at`, `route_history_consent: False`).
   - Backfill missing fields on existing `hospitals` (`verification_status: "verified"`, `operating_status: "operational"`, `contact_info`, `created_at`, `updated_at`, `version: 1`).
   - Derive/upsert `departments` and `bed_inventory` documents (General + Emergency + department allocations) from existing `hospitals.departments` and bed counts if missing.
   - Derive/upsert `hospital_status` documents from existing `hospitals` operational/crowd fields if missing.
   - Normalize `status_history` records (ensure `changed_by`, `previous_values`, `updated_values`, `timestamp`, `change_reason` exist alongside legacy keys if queried).
   - Apply indexes and `$jsonSchema` validators safely.

---

## 7. Dependencies to Install

- **Backend:**
  - `httpx>=0.28` (for async OSRM HTTP requests in `routing_service.py` and FastAPI `TestClient`).
  - Dev/Test: `pytest`, `mongomock` (into `.venv` so tests run cleanly in one environment).
- **Frontend:**
  - `recharts` (requested in prompt Section 10 for Analytics & Reporting).
  - Dev/Test: `vitest`, `@testing-library/react`, `@testing-library/jest-dom`, `jsdom` (for mandatory frontend tests).

---

## 8. Potential Technical Risks & Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| **Public OSRM demo server unreachable / rate-limited / offline in sandbox** | Route endpoint fails during live demo or tests | Configurable `ROUTING_PROVIDER` / `OSRM_BASE_URL`; strict HTTP timeout; clear user-facing error + retry button (never fake a straight-line road route); unit/API tests mock `httpx` transport so tests pass deterministically offline. |
| **Standalone MongoDB lacks multi-document transactions** | `session.with_transaction()` raises `OperationFailure` (code 20) on standalone `mongod` | Detect replica-set capability via `hello` command; use real transactions when supported, and atomic conditional update + compensating write + `transaction_mode` metadata when standalone; document replica-set setup in `DATABASE_SCHEMA.md` and `README.md`. |
| **`mongomock` limitations (`$geoNear`, `$jsonSchema`, transactions)** | Tests using `mongomock` differ from real MongoDB | Test `$nearSphere` / `$geoNear` with a clean abstraction that uses MongoDB `$geoNear` aggregation in production and gracefully handles `mongomock` in unit tests, while explicitly testing concurrency, validation, and transactions against mock/real MongoDB behaviors. |
| **Schema migration breaking existing `HospitalCard` / `test_api.py` contracts** | Existing API clients or regression tests fail | Keep `serialize_hospital()` output backward-compatible (`hospital_id`, `hospital_name`, `lat`, `lng`, `available_general_beds`, etc.) while enriching with normalized collections and `version`. |
| **Patient location privacy** | Exact GPS coordinates persisted unnecessarily | Require explicit opt-in (`route_history_consent`) before saving `route_history`, store coarse/truncated coordinates or hospital-level destination + rounded origin where appropriate, and provide user deletion controls. |
