# MedRoute-AI — Implementation Plan

This plan sequences all enhancements across 7 controlled phases. Each phase concludes with verification tests, file inventory review, and bug resolution before starting the next phase.

---

## Phase Sequence & Dependencies

```text
Phase 0 (Audit & Plan)
   └─▶ Phase 1 (Database, Migration, Validation, Auth & Security Foundation)
          ├─▶ Phase 2 (Integrated Road Navigation: Backend Routing + Leaflet UI)
          ├─▶ Phase 3 (Hospital Discovery, Geospatial $geoNear & Department Ranking)
          │      └─▶ Phase 4 (Patient Workspace: Profile, Saved, History, Visits, Notifications)
          ├─▶ Phase 5 (Hospital Staff Workspace: Profile, Depts, Beds, Visits, History)
          └─▶ Phase 6 (Administrator Workspace & Real-Data Recharts Analytics)
                 └─▶ Phase 7 (Full Regression, Security Review, Docs & Final QA)
```

---

## Phase 1 — Foundation (Database, Migrations, Validation, Auth & Security)
**Dependencies:** Phase 0 complete.

### Scope
1. Update `requirements.txt` and `.env.example`; verify Python `.venv` test environment (`httpx`, `pytest`, `mongomock`).
2. Design and implement full MongoDB collections in `backend/database.py` & `backend/models.py`:
   - `users` (add `role` in `patient | hospital_staff | admin`, `phone`, `account_status`, `route_history_consent`, `created_at`, `updated_at`)
   - `hospitals` (GeoJSON `location`, `contact_info`, `verification_status`, `operating_status`, `version`, `created_at`, `updated_at`)
   - `departments` (`department_id`, `hospital_id`, `department_name`, `available_services`, `department_status`, `created_at`, `updated_at`)
   - `bed_inventory` (`inventory_id`, `hospital_id`, `department_id`, `bed_type`, `total_beds`, `occupied_beds`, `available_beds`, `last_updated`, `version`)
   - `hospital_status` (`hospital_id`, `staffed_patient_capacity`, `current_emergency_patients`, `emergency_available`, `crowd_index`, `crowd_level`, `operating_status`, `last_updated`, `version`)
   - `status_history` (`hospital_id`, `changed_by`, `previous_values`, `updated_values`, `timestamp`, `change_reason`, legacy compat fields)
   - `visits`, `saved_hospitals`, `route_history`, `notifications`, `revoked_tokens`, `system_settings`
3. Add all required MongoDB indexes (`unique`, `2dsphere`, compound indexes) and `$jsonSchema` validation helpers.
4. Implement replica-set detection + MongoDB multi-document transaction helper with documented standalone fallback (`backend/database.py`).
5. Implement optimistic concurrency control (`version` check on updates, returning `409 Conflict` on stale version).
6. Implement `backend/auth.py` (registration, login, logout token revocation, `/api/auth/me`, RBAC guards, basic sliding-window rate limiter).
7. Create `backend/migrations.py` for non-destructive backfill and update `backend/seed_data.py` to seed patients, staff, and admin accounts plus normalized departments, bed inventories, and initial status history.
8. Preserve existing `/api/health`, `/api/auth/login`, `/api/hospitals`, `/api/hospitals/nearby`, `/api/hospitals/{id}`, `/api/hospitals/{id}/status`, `/api/recommendations`, `/ws/hospitals`.

### Acceptance Criteria
- Existing `test_logic.py` and `test_api.py` pass without relaxing assertions.
- New tests pass for: user registration/login/logout/revocation, RBAC (401/403), schema/bed invariant validation (422), optimistic concurrency conflict (409), transaction + fallback consistency, and non-destructive migration.

---

## Phase 2 — Integrated Road Navigation
**Dependencies:** Phase 1 complete.

### Scope
1. Create `backend/routing_service.py` with provider abstraction (`ROUTING_PROVIDER`, `OSRM_BASE_URL`, `ROUTING_TIMEOUT_SECONDS`) supporting driving/walking/cycling modes where available, returning GeoJSON LineString geometry, distance (`km`, `meters`), duration (`minutes`, `seconds`), turn-by-turn `steps`, and `alternatives`.
2. Add `GET /api/routes` endpoint in `backend/routers/routes.py` with coordinate validation, error mapping (502/504 on upstream failure without fabricating a route), and optional consented `route_history` saving.
3. Update `frontend/src/utils.js` and `frontend/src/components/HospitalCard.jsx` & `HospitalMap.jsx` to remove mandatory external OpenStreetMap redirects (`navUrl` replaced by in-app route triggering).
4. Create `frontend/src/components/RoutePanel.jsx` showing origin/destination labels, road distance, road ETA, provider badge, alternative route selector, turn-by-turn instruction list, loading spinner, error banner, and retry button.
5. Update `HospitalMap.jsx` to render GeoJSON road polylines (active route highlighted, alternatives selectable), clear start/destination markers, and fit bounds to the route.

### Acceptance Criteria
- Selecting a hospital or clicking "Get Route" calculates and draws a road route directly inside Leaflet without leaving MedRoute-AI.
- Straight-line 22 km/h ETA is no longer presented as road ETA.
- When the routing provider fails, a clear error + retry button is shown, the selected hospital remains selected, and no straight-line fake route is drawn.

---

## Phase 3 — Hospital Discovery & Department-Aware Recommendations
**Dependencies:** Phase 1 & Phase 2 complete.

### Scope
1. Enhance `backend/ranking.py` and `GET /api/recommendations` to:
   - Pre-filter nearby operational & verified hospitals using MongoDB `$geoNear` aggregation (with unit-test fallback if needed).
   - Accept filters: `q` (name/address), `department`, `min_beds`, `emergency_available`, `radius_km`, `crowd_level`, `operating_status`, `need`.
   - Exclude hospitals lacking the requested active department or sufficient beds, explaining why clearly.
   - Ensure distance alone cannot override unavailable required department or capacity.
2. Enhance `GET /api/hospitals` and `GET /api/hospitals/{id}` to include normalized departments, per-department bed summary, `operating_status`, `verification_status`, and `version`.
3. Update `PatientPortal.jsx` with the full set of discovery filters (name, department, min beds, emergency availability, radius, crowd level, operational status) and transparent recommendation breakdown.

### Acceptance Criteria
- Searching by department excludes/down-ranks hospitals without that active department.
- `$geoNear` filters hospitals at the database level before scoring.
- All required filters work in UI and API.

---

## Phase 4 — Patient Workspace & Real-Time Notifications
**Dependencies:** Phase 1–3 complete.

### Scope
1. Implement `backend/routers/patient.py` endpoints:
   - Profile (`GET/PATCH /api/auth/me` including `route_history_consent` toggle & phone/name)
   - Saved Hospitals (`GET/POST/DELETE /api/patient/saved-hospitals`)
   - Route/Search History (`GET/DELETE /api/patient/route-history`)
   - Visit Requests (`GET/POST/PATCH /api/visits` — clearly labeled as availability check-in / visit request, NOT confirmed admission)
   - Notifications (`GET/PATCH /api/notifications`)
2. Enhance `websocket_manager.py` & `/ws/notifications` (authenticated JWT query/subprotocol or token message) so user/staff notifications arrive in real time without exposing patient data on public channels, with deduplication by event ID and polling fallback.
3. Build `AuthContext.jsx`, `AppShell.jsx`, `AuthPage.jsx`, `PatientWorkspace.jsx`, and integrate role-based Patient navigation (`Dashboard`, `Find Hospitals`, `Departments`, `Map & Navigation`, `Saved Hospitals`, `My Visits`, `Notifications`, `Profile`).

### Acceptance Criteria
- Patients can register, sign in, manage profile & history consent, save hospitals, request/cancel visits, view/clear route history, and receive notifications.
- Unauthenticated or cross-user access to patient resources returns 401/403.

---

## Phase 5 — Hospital Staff Workspace
**Dependencies:** Phase 1, 3, 4 complete.

### Scope
1. Implement `backend/routers/staff.py` endpoints (enforcing `hospital_staff` role + `authorized_hospital_id` ownership):
   - Hospital Profile (`PATCH /api/staff/hospitals/{id}/profile`)
   - Departments CRUD (`GET/POST/PATCH /api/staff/hospitals/{id}/departments`)
   - Bed Inventory updates (`PATCH /api/staff/hospitals/{id}/beds` with optimistic concurrency `version` and invariant enforcement)
   - Operational & Crowd Status updates (updating `hospitals`, `hospital_status`, `bed_inventory`, and writing `status_history` atomically)
   - Visit Request status management (`GET/PATCH /api/staff/hospitals/{id}/visits`, generating patient notification)
   - Status History (`GET /api/staff/hospitals/{id}/status-history`)
   - Staff list for hospital (`GET /api/staff/hospitals/{id}/team`)
2. Upgrade `HospitalDashboard.jsx` into a structured Hospital Staff Workspace with navigation (`Dashboard`, `Hospital Profile`, `Departments`, `Bed Inventory`, `Availability Management`, `Visit Requests`, `Status History`), confirmation dialogs, and 409 conflict refresh prompts.

### Acceptance Criteria
- Staff can manage their own hospital's profile, departments, bed inventory, availability, and visit requests; attempts against other hospitals fail with 403.
- Concurrent conflicting updates return 409 and prompt reload instead of overwriting.
- Every status/bed change writes a complete `status_history` audit entry.

---

## Phase 6 — Administrator Workspace & Analytics
**Dependencies:** Phase 1, 3, 4, 5 complete.

### Scope
1. Implement `backend/routers/admin.py` and `backend/routers/analytics.py` (enforcing `admin` role):
   - Hospital registration & verification (`GET/POST /api/admin/hospitals`, `PATCH /api/admin/hospitals/{id}/verify`)
   - User & Staff management (`GET/POST/PATCH /api/admin/users`, assign hospital staff, suspend/activate accounts)
   - Audit log inspection (`GET /api/admin/audit-logs` with hospital, user, date-range filters & pagination)
   - System configuration (`GET/PATCH /api/admin/settings`)
   - Analytics (`GET /api/admin/analytics` with `start_date`, `end_date`): total & operational hospitals, bed availability, occupancy trends from `status_history`, department-wise availability, crowd trends, status change counts, search/route activity counts, clearly tagging current vs. historical vs. simulated records.
2. Build `frontend/src/pages/AdminDashboard.jsx` with navigation (`Overview`, `Hospitals`, `Users`, `Staff`, `Analytics`, `Audit Logs`, `Settings`) and Recharts visualizations with honest empty states when historical data is sparse.

### Acceptance Criteria
- Non-admin tokens receive 403 on all `/api/admin/*` endpoints.
- Analytics charts reflect actual database records and show clear empty states rather than fabricated points.

---

## Phase 7 — Final QA, Testing & Documentation
**Dependencies:** Phases 1–6 complete.

### Scope
1. Run full backend test suite (`pytest -v`) including concurrency, transaction/fallback, geospatial, routing, RBAC, and integration tests.
2. Run full frontend test suite (`vitest run`) and production build (`npm run build`).
3. Perform security review (no exposed secrets, injection protection, strict CORS, input validation, privacy checks).
4. Inspect MongoDB query plans (`explain()` verification test/script) and confirm index usage.
5. Create/update required documentation:
   - `DATABASE_SCHEMA.md` (with Mermaid ER diagram)
   - `API_DOCUMENTATION.md`
   - `TEST_REPORT.md`
   - `README.md`
   - `.env.example`

### Acceptance Criteria
- All Section 19 acceptance checklist items verified and passing.
