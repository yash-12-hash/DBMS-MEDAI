# MedRoute-AI — Healthcare Discovery, Availability & Integrated Navigation Platform

MedRoute-AI is a full-stack healthcare discovery, operational capacity monitoring, and integrated hospital navigation platform built with **React**, **Leaflet**, **OpenStreetMap**, **FastAPI**, **MongoDB**, and **WebSockets**.

> **Medical & Data Safety Notice:** All seeded Pune hospitals (`H001`–`H005`) are **simulated demonstration records** (`is_simulated: true`) using real OpenStreetMap coordinates with prototype capacity figures. MedRoute-AI is an operational availability and route-planning aid—it does **not** provide medical diagnosis, clinical triage, appointment confirmation, or guaranteed hospital admission. In an emergency, call **112**.

---

## Key Capabilities

1. **Integrated Road Navigation (`GET /api/routes` + Leaflet GeoJSON)**
   - Calculates real road routes via a configurable routing provider (`OSRM` default via `OSRM_BASE_URL`), never redirecting users to external directions webpages and never fabricating straight-line routes or fixed-speed ETAs on failure.
   - Displays road distance, estimated road duration, alternative routes, and turn-by-turn instructions inside the app, with loading, error, and retry states.
2. **Department-Aware Discovery & Geospatial Recommendations**
   - Uses MongoDB `2dsphere` geospatial queries (`$geoNear` / `$nearSphere`) to pre-filter nearby hospitals before weighted scoring (`distance`, `beds`, `crowd`, `freshness`, `emergency_service`).
   - Filters by hospital name, medical department, minimum available beds, emergency availability, distance radius, crowd level, and operational status, with transparent per-hospital explanations and exclusion reasons.
3. **Normalized MongoDB DBMS Architecture**
   - 12 collections: `users`, `hospitals`, `departments`, `bed_inventory`, `hospital_status`, `status_history`, `visits`, `saved_hospitals`, `route_history`, `notifications`, `revoked_tokens`, `system_settings`.
   - Enforces `available_beds = total_beds - occupied_beds`, `$jsonSchema` collection validators, optimistic concurrency control (`version` checks returning `409 Conflict`), and runtime-detected MongoDB multi-document ACID transactions with documented standalone fallback.
4. **Role-Based Workspaces & Real-Time WebSockets**
   - **Patient Workspace:** Discovery map, integrated navigation, department directory, saved hospitals, opt-in coarse route history with TTL retention, visit arrival requests, profile/privacy settings, and live notifications (`/ws/notifications`).
   - **Hospital Staff Workspace:** Scoped to `authorized_hospital_id` — manage hospital profile, departments, bed inventory, crowd/operational availability, incoming visit requests, and audit history.
   - **Administrator Workspace:** Register and verify hospitals, manage users/staff, inspect audit logs, configure system thresholds, and view real-data Recharts analytics with date-range filtering.

---

## Prerequisites

- **Python** 3.10+ (tested on 3.12.8)
- **Node.js** 18+ (tested on v24.4.1)
- **MongoDB** 7.0+ (local standalone, local replica set for ACID transactions, or MongoDB Atlas)

### Running MongoDB with Replica Set (Recommended for Transactions)
```bash
docker run -d --name mongo -p 27017:27017 mongo:7 --replSet rs0
docker exec -it mongo mongosh --eval "rs.initiate()"
```
Set `MONGODB_URI=mongodb://localhost:27017/?replicaSet=rs0` in `.env` (and optionally `REQUIRE_TRANSACTIONS=true` in production). If running standalone MongoDB without a replica set (`REQUIRE_TRANSACTIONS=false`), MedRoute-AI automatically detects this and uses optimistic locking + compensating rollback (reported explicitly in `GET /api/health`).

---

## Setup & Run

### 1. Environment Configuration
```bash
cp .env.example .env
# Generate a strong JWT secret:
python -c "import secrets; print(secrets.token_urlsafe(48))"
```
Put the generated value into `JWT_SECRET` in `.env`. Never commit `.env` or put real secrets in `.env.example`.

### 2. Backend Setup & Seed
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cd backend
python seed_data.py
uvicorn main:app --reload --port 8000
```
- API Docs: `http://localhost:8000/docs`
- Health Check: `http://localhost:8000/api/health`

To migrate an existing pre-v2 database without deleting user data:
```bash
cd backend
python -c "from database import get_db, ensure_indexes; from migrations import migrate_database; db=get_db(); ensure_indexes(db); print(migrate_database(db))"
```

### 3. Frontend Setup
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`. Vite proxies `/api` and `/ws` to `http://localhost:8000`.

---

## Demo Accounts (Simulated Prototype Data)

Default password for all demo accounts is `Demo@12345` (configurable via `.env`):

| Role | Email | Scope |
|---|---|---|
| Patient | `patient@example.com` | Patient discovery, saved hospitals, visits, route history |
| Hospital Staff | `staff.a@example.com` … `staff.e@example.com` | Authorized for `H001` … `H005` respectively |
| Administrator | `admin@example.com` | Full network management, analytics, audit logs, settings |

---

## Running Tests

**Backend (26 tests, uses `mongomock`, no live MongoDB required):**
```bash
cd backend
pytest -v
```

**Frontend (9 tests + production build):**
```bash
cd frontend
npm test
npm run build
```

---

## Documentation Index
- [PROJECT_AUDIT.md](PROJECT_AUDIT.md) — Phase 0 repository audit and gap analysis
- [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) — Phased execution roadmap
- [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) — Collections, ER diagram, indexes, transactions & concurrency
- [API_DOCUMENTATION.md](API_DOCUMENTATION.md) — REST and WebSocket endpoint reference
- [TEST_REPORT.md](TEST_REPORT.md) — Automated test execution report

---

## Known Limitations & Future Improvements
- **Public OSRM Demo Server:** Default `https://router.project-osrm.org` only serves driving/car routing reliably, so `ROUTING_SUPPORTED_MODES` defaults to `driving` and walking/cycling buttons are disabled in the UI unless `OSRM_BASE_URL` points to a self-hosted multi-profile OSRM instance with `ROUTING_SUPPORTED_MODES=driving,walking,cycling`.
- **In-Memory Rate Limiter:** `SlidingWindowRateLimiter` in `backend/auth.py` stores counters per process; multi-worker production deployments should back rate limiting with Redis.
- **Frontend Bundle Size:** Production build outputs a ~878 kB bundle (mostly Recharts + Leaflet); route-based `React.lazy()` code splitting can further reduce initial load size.
