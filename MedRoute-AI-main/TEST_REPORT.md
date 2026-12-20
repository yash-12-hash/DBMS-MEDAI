# MedRoute-AI — Test Report

**Test Date:** 2026-12-20  
**Environment:** Windows 11, Python 3.12.8 (`.venv`), Node.js v24.4.1, Vitest 2.1.9, Vite 5.4.21.

---

## 1. Backend Automated Test Suite (`pytest -v`)

**Command:** `.\.venv\Scripts\python.exe -m pytest -v` (inside `backend/`)  
**Database Test Double:** `mongomock 4.3.0` (in-memory MongoDB client)  
**External Routing Provider Double:** `httpx.AsyncClient.get` monkeypatched for deterministic offline execution  
**Result:** **34 passed, 0 failed** (duration: 25.49s)

### Test Breakdown

| File | Tests | Coverage |
|---|---|---|
| `backend/tests/test_api.py` | 6 passed | Hospital listing, simulated flag, login 401, staff update 401/403/422, status persistence, WebSocket `snapshot` & `hospital_update` broadcast, ranking recalculation, outdated re-publish |
| `backend/tests/test_logic.py` | 6 passed | Crowd index thresholds (`low`/`moderate`/`high`/`unknown`), zero/null capacity safety, bed invariant validation, Haversine distance sanity, ranking exclusion reasons, empty-radius message |
| `backend/tests/test_db_concurrency.py` | 11 passed | Normalized collection seeding, optimistic concurrency `409 Conflict` on stale `version`, standalone compensating rollback on mid-write failure, newly created record cleanup after failure, concurrent record preservation during `DuplicateKeyError` race, `admin_create_hospital` multi-collection cleanup on failure, non-destructive `migrate_database()`, `REQUIRE_TRANSACTIONS=true` explicit `503` on standalone MongoDB, replica-set `session.with_transaction` commit & abort handling, admin verification concurrency, 10-collection schema validators & indexes |
| `backend/tests/test_security.py` | 2 passed | Patient registration, duplicate email `409`, profile read/update, JWT revocation on `/api/auth/logout`, patient-to-staff `403`, suspended account `403` blocking |
| `backend/tests/test_routing.py` | 4 passed | `GET /api/routes` GeoJSON LineString + turn-by-turn steps + alternatives, consented coarse `route_history` saving, `504` error on timeout without fabricating a route, unconsented no-save check, `GET /api/routes/capabilities` and `422` rejection for disabled travel modes |
| `backend/tests/test_workspaces.py` | 5 passed | Department-aware exclusion (`H001` excluded when `Cardiology` requested), patient saved hospitals + visit request + staff acknowledgement + authenticated `/ws/notifications`, staff department/bed CRUD + 409 version lock + 403 isolation, admin RBAC + verification + analytics + audit logs, `/api/hospitals/nearby` + `/api/departments` + empty date-range analytics |

---

## 2. Frontend Automated Test Suite (`npm test`)

**Command:** `npm test` (`vitest run`, inside `frontend/`)  
**Environment:** `jsdom` + `@testing-library/react`  
**Result:** **10 passed, 0 failed** (duration: 8.46s)

---

## 3. Production Build Verification

**Command:** `npm run build` (`vite build`, inside `frontend/`)  
**Result:** **Succeeded** (661 modules transformed in 6.08s). `frontend/dist/` was removed afterward as a regenerable build artifact.

---

## 4. Scope Notes & Observed Limitations
- Backend API tests used `mongomock` and mocked `httpx` responses because no local `mongod` service was running on `localhost:27017` and outbound internet access was disabled inside the sandbox.
- MongoDB `$geoNear` aggregation, `$jsonSchema` validators across 10 core collections, and `session.with_transaction` have verified production paths in `backend/main.py` and `backend/database.py` (with explicit unit test coverage for transaction commit/abort, standalone fallback, and rollback cleanup). Running `python backend/seed_data.py` against a live MongoDB 7+ replica set is recommended in deployment.
