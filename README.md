# Job Application Tracker – API + Web UI

REST API for tracking job applications: applications and their status history, interview scheduling
(with conflict detection), reminders and notifications, and dashboard statistics.

**Stack:** Python 3.12 · FastAPI · SQLAlchemy 2 · PostgreSQL 16 · Redis 7 (rate limiting) · Alembic · Pydantic v2 · JWT (PyJWT 2.10) · bcrypt · dependency-free ES-module frontend served by nginx · pytest · Node test runner · Playwright · Docker Compose

> The issues found and fixed are in **[AUDIT.md](AUDIT.md)** (first pass) and **[VERIFICATION.md](VERIFICATION.md)** (second pass: what was changed, what was actually executed, and what is still unverified).

---

## 1. Architecture

```
 browser ──HTTPS──► TLS proxy ──► frontend (nginx, static UI) ──/api──► api ×N (uvicorn, stateless, no scheduler)
                                                                          │            │
                                                              Redis (shared rate-limit │ SQLAlchemy
                                                              counters, disposable)    ▼
 ┌──────────┐ one-shot  ┌────────────────────────┐   claims rows      ┌──────────────────────────┐
 │ migrate  │──────────►│ PostgreSQL (pgdata vol)│◄───────────────────│ worker ×M (scheduler)    │
 │ (alembic)│ before    │                        │ FOR UPDATE SKIP    │ retries, dead-letter,    │
 └──────────┘ api/worker└────────────────────────┘ LOCKED             │ heartbeat + healthcheck  │
                                                                      └──────────────────────────┘
```

* **api** – stateless HTTP service; any number of replicas.
* **migrate** – runs `python -m app.db.migrate` **once** per deployment, before api/worker start.
* **worker** – `python -m app.worker`; turns due reminders into notifications. Several workers are safe.
* **redis** – shared counters for rate limiting only (no business data; losing it just resets the counters).
* **frontend** – nginx serving the UI and proxying `/api` same-origin (so the bundled UI needs no CORS), with a strict CSP.
* Code layout: `routes` (HTTP) → `services` (business rules, transactions) → `models` (SQLAlchemy). Configuration in `app/core/config.py`.

```
app/            main.py · worker.py · scheduler.py · api/ · services/ · models/ · schemas/ · core/ · db/
migrations/     Alembic env + versions/0001 (baseline), 0002 (integrity constraints)
tests/          219 tests (unit, API, security, regression, concurrency, migrations)
```

## 2. Prerequisites
Python 3.12+, PostgreSQL 16 (the version tested; Docker uses `postgres:16-alpine`), Docker + Docker Compose v2 (optional).

## 3. Configuration (environment variables)

`ENVIRONMENT` selects the profile: `development` (default), `testing`, `production`. **Production refuses to
start** if the configuration is unsafe (all problems are listed in the error).

| Variable | Default | Notes |
|----------|---------|-------|
| `ENVIRONMENT` | `development` | `production` enables strict validation. The Docker image defaults to `production`. |
| `SECRET_KEY` | *(none)* | **Required in production**, ≥32 chars, random. Dev/test fall back to a local-only value. `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `DATABASE_URL` | *(none)* | **Required in production**; default `postgres:postgres` credentials are rejected. Dev default: local PostgreSQL. |
| `CORS_ORIGINS` | *(empty)* | Comma-separated or JSON list. **Required in production, `*` rejected.** Empty = no browser origin allowed. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | JWT lifetime |
| `BCRYPT_ROUNDS` | `12` | ≥10 enforced in production |
| `AUTO_CREATE_TABLES` | dev/test: `true`, prod: `false` | `create_all()` for development only. **Production uses Alembic.** |
| `ENABLE_SCHEDULER` | dev: `true`, prod: `false` | Embedded scheduler inside the API process (dev convenience). Production uses the `worker`. |
| `SCHEDULER_INTERVAL_SECONDS` | `60` | Worker / embedded scheduler tick |
| `INTERVIEW_REMINDER_HOURS_BEFORE` | `24` | Lead time of the auto interview reminder |
| `LOG_LEVEL` | `INFO` | |
| `DB_CONNECT_RETRIES` / `DB_CONNECT_RETRY_DELAY_SECONDS` | `30` / `2` | The API, worker and migrate wait for the DB |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `postgres` / **required** / `job_tracker` | Docker Compose only |
| `API_PORT` / `WEB_PORT` | `8000` / `8080` | Host ports (bound to `127.0.0.1`) |
| `REDIS_URL` | *(empty)* | **Required in production** (`redis://:password@redis:6379/0`). Empty in development = per-process memory limiter (not distributed). |
| `REDIS_PASSWORD` | **required** | Docker Compose only; used to build `REDIS_URL`. |
| `RATE_LIMIT_ENABLED` | `true` | Cannot be disabled in production. |
| `RATE_LIMIT_LOGIN_PER_IP` / `_PER_ACCOUNT` | `20`/min · `10`/15 min | Brute force and credential stuffing (per account, across IPs). |
| `RATE_LIMIT_REGISTER_PER_IP` / `RATE_LIMIT_API_PER_USER` | `20`/h · `600`/min | |
| `TRUSTED_PROXY_COUNT` | `0` (compose: `1`) | Reverse-proxy hops whose `X-Forwarded-For` is trusted; `0` ignores the header (no spoofing). |
| `MAX_REQUEST_BYTES` | `1048576` | Larger bodies get `413` before parsing. |
| `REMINDER_MAX_ATTEMPTS` / `REMINDER_RETRY_BASE_SECONDS` | `5` / `30` | Failed deliveries retry with exponential backoff, then are dead-lettered. |

`.env.example` documents every variable with safe placeholders. Never commit `.env`.

## 4. Local development (no Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export ENVIRONMENT=development
export DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/job_tracker   # or any PostgreSQL
uvicorn app.main:app --reload          # tables auto-created, scheduler embedded
```
Swagger UI: http://localhost:8000/docs. To exercise the production-style flow instead, run
`python -m app.db.migrate` and `python -m app.worker` (set `AUTO_CREATE_TABLES=false`).

## 5. Docker

```bash
cp .env.example .env     # set SECRET_KEY, POSTGRES_PASSWORD, REDIS_PASSWORD, CORS_ORIGINS
docker compose up -d --build
docker compose logs migrate        # shows the migration result
curl http://127.0.0.1:8000/health          # API readiness (database reachable)
curl http://127.0.0.1:8000/health/worker   # 200 only while a worker is alive; lists failed/overdue reminders
open http://127.0.0.1:8080                  # the web UI
```
Startup order: `db` + `redis` (healthy) → `migrate` (exits 0) → `api` + `worker` → `frontend`. The database has no published port.
The API listens on `127.0.0.1:${API_PORT}`; put a TLS reverse proxy in front.

Run the tests in a container: `docker compose --profile test run --rm tests`.

**Never run `docker compose down -v`** on a database you care about – it deletes the `pgdata` volume.
`docker compose down` / `stop` / `restart` keep your data.

## 6. Database migrations (Alembic)

| Task | Command |
|------|---------|
| Apply all migrations (also baselines legacy DBs) | `python -m app.db.migrate`  (Docker: runs automatically via `migrate`) |
| Check the DB is at head | `python -m app.db.migrate --check` |
| Current revision | `alembic current` |
| Create a migration after changing models | `alembic revision --autogenerate -m "describe change"` then **review the file** |
| Roll back one step | `alembic downgrade -1` (take a backup first) |

Rules: migrations are additive; they are applied by the `migrate` step **once**, never by each replica. In
production the API/worker refuse to start if the schema is not at the latest revision.
Do **not** run `alembic downgrade base` on real data (it drops every table).

**Adopting an existing database** (created by the first release with `create_all`): nothing to do – `app.db.migrate`
detects the tables without an `alembic_version`, *stamps* them at baseline `0001` (no DDL, no data touched) and then upgrades.
A partial/unknown schema is refused rather than guessed. Manual equivalent: `alembic stamp 0001 && alembic upgrade head`.

### Upgrading an existing Docker deployment safely
1. **Back up** (old stack still running): `docker compose exec -T db pg_dump -U postgres job_tracker > backup-$(date +%F).sql`
2. Keep the same project directory/name so the **same `pgdata` volume** is reused. Do not use `-v`.
3. The old default DB password was `postgres`, which the new configuration rejects. Change it in place:
   `docker compose exec db psql -U postgres -c "ALTER USER postgres PASSWORD '<new-password>'"` and set the same value as `POSTGRES_PASSWORD` in `.env`.
4. Set `SECRET_KEY` and `CORS_ORIGINS` in `.env` (changing `SECRET_KEY` invalidates existing tokens; users log in again).
5. `docker compose up -d --build`, then `docker compose logs migrate` (expect "stamping it at '0001'" and the upgrade to `0002`).
6. Roll back if needed: restore the backup, or `alembic downgrade 0001` (additive changes only) and redeploy the previous version.

### Backup and restore
```bash
docker compose exec -T db pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" > backup.sql          # backup
docker compose stop api worker
docker compose exec -T db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" < backup.sql           # restore into an EMPTY database
docker compose start api worker
```

## 7. Scheduler / worker and multi-replica deployment
* Reminders are delivered by `python -m app.worker` (service `worker`). Each due reminder is claimed in its own
  transaction with `SELECT … FOR UPDATE SKIP LOCKED`; the notification and the `notified` flag commit together, and
  a unique `dedupe_key` makes delivery idempotent. Running several workers, or the lazy delivery that happens when a user
  reads `/notifications`, cannot create duplicates; a crash leaves the reminder undelivered, so it is retried.
* **API replicas**: set `ENABLE_SCHEDULER=false` (compose does), run `docker compose up -d --scale api=3` behind a load balancer
  (remove the single host port mapping, or let the proxy reach the replicas on the compose network).
* **Retries and dead-letter**: a delivery that raises is rolled back, then `attempts`/`next_attempt_at` are recorded (exponential backoff
  30 s → 60 s → … capped at 1 h). After `REMINDER_MAX_ATTEMPTS` the reminder gets `failed_at` and is no longer retried automatically; it is
  shown as *Delivery failed* in the UI, counted in `/health/worker`, and re-armed by rescheduling or re-opening it. If the database is down, nothing
  is recorded and the reminder is simply picked up again on the next tick, so nothing is lost. Delivery is **at-least-once with idempotent
  effects** (the notification is deduplicated by a unique key); there is no external channel, so exactly-once semantics are not needed.
* **Health**: each tick upserts a row in `worker_heartbeats` and touches `/tmp/worker-heartbeat` only if processing succeeded; the container
  healthcheck (`python -m app.worker --healthcheck`) fails when that file is older than 3 ticks + 30 s, and `/health/worker` reports live workers.
* Interview scheduling is serialised per user with a PostgreSQL advisory lock, so it is safe across replicas.
* Shutdown: workers and the embedded scheduler finish the current tick on SIGTERM; uvicorn drains requests (`--timeout-graceful-shutdown 25`).

## 8. Authentication
```bash
curl -X POST localhost:8000/api/v1/auth/register -H 'Content-Type: application/json' \
     -d '{"email":"me@example.com","full_name":"Me","password":"Password123"}'
TOKEN=$(curl -s -X POST localhost:8000/api/v1/auth/login -d 'username=me@example.com&password=Password123' | jq -r .access_token)
curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/v1/auth/me
```
Passwords: 8–72 bytes with a letter and a digit, bcrypt-hashed. `POST /auth/login/json` accepts JSON. Tokens are HS256 JWTs with
required `sub/exp/iat/type` claims. Every resource is scoped to its owner (another user's id is a 404).

## 9. API reference (base `/api/v1`; interactive docs at `/docs`)
| Area | Endpoints |
|------|-----------|
| Auth | `POST /auth/register` · `POST /auth/login` · `POST /auth/login/json` · `GET /auth/me` |
| Applications | `POST/GET /applications` (filters: `status,q,source,job_type,applied_from,applied_to,sort_by,order,page,page_size`) · `GET/PUT/PATCH/DELETE /applications/{id}` · `POST /applications/{id}/status` · `GET /applications/{id}/history` · `POST/GET /applications/{id}/interviews` |
| Interviews | `GET /interviews` · `GET/PUT/PATCH/DELETE /interviews/{id}` |
| Reminders | `POST/GET /reminders` · `GET/PUT/PATCH/DELETE /reminders/{id}` · `POST /reminders/check-due` |
| Notifications | `GET /notifications` · `GET /notifications/unread-count` · `PATCH /notifications/{id}/read` · `POST /notifications/read-all` · `DELETE /notifications/{id}` |
| Dashboard | `GET /dashboard/summary` · `/statistics` · `/timeline?months=` · `/sources` · `/upcoming?days=` |
| Health | `GET /health` (readiness, 503 if DB down) · `GET /health/live` |

Behavioural notes
* Setting an application to its current status is a **400** via both `POST /status` and `PATCH/PUT` (a rejected PATCH changes nothing).
* `GET /dashboard/statistics` reports **`salary_by_currency`** – currencies are never mixed or converted.
* Scheduling an interview moves `applied`/`screening` → `interviewing`, creates a reminder `INTERVIEW_REMINDER_HOURS_BEFORE` ahead
  (moved on reschedule; removed on cancel/complete; editing notes/location leaves its state untouched) and rejects overlaps with `409`.
* Errors are `{"detail": ...}`; validation errors are `[{"loc","msg","type"}]` and never echo input values. Out-of-range ids/paging → 422.

## 10. Tests and quality gates
```bash
pip install -r requirements-dev.txt
pytest                                   # whole backend suite on in-memory SQLite (+ PostgreSQL tests when available)
TEST_DATABASE_URL=postgresql+psycopg2://user:pw@localhost:5432/throwaway pytest   # whole suite on PostgreSQL (drops tables between tests!)
TEST_REDIS_URL=redis://localhost:6379/0 pytest tests/test_redis_store.py           # real Lua rate-limit script
python scripts_run_unit.py               # dependency-free unit tests (no pytest/DB needed)
ruff check . && ruff format --check . && mypy app
pip-audit -r requirements.txt            # dependency vulnerabilities (needs network)
cd frontend && npm run lint && npm test && npm run build         # Node >= 22, no npm dependencies
pip install flask playwright && playwright install chromium && python frontend/tests/e2e/run_e2e.py   # browser E2E
```
The concurrency and migration tests need PostgreSQL: they use `TEST_DATABASE_URL` if it points at PostgreSQL, otherwise a throw-away
server from the optional `pgserver` package; without either they are skipped. `.github/workflows/ci.yml` runs all of the above plus
Alembic upgrade/downgrade/`alembic check`, a 1,000-row seed + integrity audit + perf run, and a Docker Compose smoke test.

## 10a. Web UI
`frontend/` is a dependency-free single-page app (ES modules, hash routing, no build tooling): sign-in/registration, dashboard with charts,
applications (search, filter, sort, pagination, create/edit/delete, status changes, history), interviews (schedule with conflict feedback,
edit/reschedule, complete, cancel, delete), reminders (create, reschedule, complete/re-open, delete, delivery-failed state), notifications
(unread badge, mark read/all, delete). Safety: all text is inserted via `textContent` (a lint rule bans `innerHTML`/`eval`), links are
rendered only for `http(s)` URLs, the token lives in `sessionStorage`, a strict CSP is sent by nginx, and expired/invalid sessions return to login.
Development: `python3 frontend/serve_dev.py` (serves the UI on :5173 and proxies `/api` to `API_URL`, default `http://127.0.0.1:8000`).

## 10b. Rate limiting
Fixed-window counters in Redis via one atomic Lua call, shared by every API replica. Login is limited per IP **and** per account;
registration per IP; authenticated requests per user. `429` carries `Retry-After`. If Redis is unreachable, login/registration **fail closed**
(`503`) and the general API **fails open** (logged). Identifiers are hashed before they reach Redis. nginx adds a coarse per-IP limit at the edge.

## 10c. Seed data and performance checks
```bash
docker compose run --rm -e ENVIRONMENT=development migrate python -m app.db.seed --count 1000     # or locally: python -m app.db.seed --count 10000
python -m app.db.integrity                                   # audits cross-user consistency
python scripts/perf_check.py --email seed-42-0001@example.test --password 'SeedPass123!' --runs 20   # latency, SQL statements, RSS
```
The seed generates users, applications, status history, interviews (past completed/cancelled and upcoming), reminders (pending, delivered,
completed) and notifications (read/unread) from deterministic per-application bundles, so every child row is consistent with its parent and
no user has overlapping interviews. It refuses `ENVIRONMENT=production`, only inserts (seed users are `seed-<seed>-NNNN@example.test`),
`--replace` deletes only that seed's users, and `--reset-database` works only on databases named `*_test`/`*_dev` with `--confirm-database <name>`.

## 11. Production checklist
`ENVIRONMENT=production` · strong `SECRET_KEY` · non-default DB password · explicit `CORS_ORIGINS` · TLS at the proxy ·
`REDIS_URL` + `REDIS_PASSWORD` set · TLS in front of the frontend (then enable the HSTS header in `frontend/nginx.conf`) · `migrate` before every rollout · ≥1 `worker` · regular `pg_dump` backups · log shipping from stdout.

## 12. Troubleshooting
| Symptom | Cause / fix |
|---------|-------------|
| `Invalid configuration: …` at startup | Production validation – the message lists each problem (secret, DB URL, CORS …). |
| `docker compose` says `Set SECRET_KEY in .env` | Required variable missing; fill `.env`. |
| `Database schema is not at the latest migration` | Run `python -m app.db.migrate` (Docker: `docker compose run --rm migrate`). |
| `partial/unknown schema` from migrate | Some, not all, tables exist; inspect manually, then `alembic stamp <rev>` once it matches. |
| API/worker exits "Database unreachable" | DB not ready/wrong URL; check `DATABASE_URL`, raise `DB_CONNECT_RETRIES`. |
| Password with `@ : / ?` breaks the DB URL | Use URL-safe characters for `POSTGRES_PASSWORD`. |
| Reminders never become notifications | No worker running and `ENABLE_SCHEDULER=false`: start `worker` (they are also delivered when a user lists notifications). |
| Browser blocked by CORS | Add the exact origin (scheme+host+port) to `CORS_ORIGINS`. |
| 401 after upgrade | `SECRET_KEY` changed; log in again. |

## 13. Verification status
See **[VERIFICATION.md](VERIFICATION.md)** for the exact list of what was executed, with results, and what could not be verified in the
environment where this release was prepared (no PostgreSQL, Redis, Docker or network access).
