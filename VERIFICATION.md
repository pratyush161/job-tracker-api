# Verification report (second hardening pass)

This pass was prepared in a sandbox **without network access, PostgreSQL, Redis, Docker, nginx, FastAPI,
SQLAlchemy, pytest, ruff or mypy**. Anything that needs those could be written and byte-compiled but **not executed**.
Nothing below is estimated: "executed" means it ran in that sandbox and the result is quoted.

## Executed here (results)

| Check | Result |
|---|---|
| `python -m compileall app migrations scripts tests` | OK |
| Dependency-free Python unit tests (`python scripts_run_unit.py`): rate-limit core, Redis store (fake client), client-IP parsing, retry policy, ASGI size-limit/headers middleware, URL validation, seed generator invariants | **37 passed, 0 failed** |
| Frontend unit tests (`node --test`) – API client, error normalisation, token expiry, validation, router/open-redirect guard, date/time conversion, chart maths | **18 passed, 0 failed**, identical in 3 time zones (Asia/Kolkata, America/Los_Angeles, UTC) |
| Frontend lint (syntax + banned `innerHTML`/`eval`/`localStorage`/inline handlers) and build | 18 files, 0 problems; `dist/` produced |
| Browser E2E in real Chromium (Playwright), 25 scenarios, strict CSP enforced | **25 passed, 0 failed**, two consecutive runs. **Run against a contract mock of the API (`frontend/tests/e2e/mock_api.py`), not the real backend.** |
| `docker-compose.yml` and CI workflow parse as YAML | OK (structure only) |
| Seed generator at 1,000 / 5,000 / 10,000 rows | 1,000 / 5,003 / 10,004 rows in 11 / 62 / 116 ms; all entity types present, no overlapping interviews per user, history monotonic (asserted by tests) |

E2E scenarios cover: protected-route redirect, registration validation and duplicate email, login/logout, dashboard, application
create/edit/delete (with confirmation), status change + history, interview scheduling with overlap (409) feedback, interview
complete/cancel/edit/delete, application picker, a due reminder becoming an unread notification (badge), reminder
complete/re-open/reschedule/delete, notifications read/read-all/delete, dashboard numbers, search/filter/sort/pagination over 41 rows,
XSS payloads rendered inertly, keyboard/ARIA basics, 375 px mobile layout without horizontal overflow, 429 messaging, server-unreachable
state with retry, session expiry, and zero JS errors / 5xx during the run.

## NOT executed (must be run once in a real environment)

| Item | Why it matters / where |
|---|---|
| Whole backend pytest suite (previous 219 tests **and** the new ones) | `pytest` – new tests: `test_rate_limit_api.py`, `test_reminder_retry.py`, `test_worker_health.py`, `test_request_limits.py`, `test_seed.py`, `test_migration_0003.py`, `test_redis_store.py`, additions in `test_security_hardening.py` and `test_config.py` |
| Migration `0003` on PostgreSQL (upgrade, downgrade, data preserved), `alembic check`, legacy-baseline detection change in `app/db/migrate.py` | `tests/test_migration_0003.py`, CI step "Alembic" |
| Rate-limit Lua script against real Redis; fail-closed/fail-open paths through the API | `tests/test_redis_store.py` (needs `TEST_REDIS_URL`) |
| Seeding 1,000/5,000/10,000 rows **into a database**, integrity audit, API latency / SQL statement count / memory | `python -m app.db.seed`, `python -m app.db.integrity`, `scripts/perf_check.py`. **No performance numbers exist yet** – none are claimed. |
| Restart scenarios A–F (API restart, worker restart, full restart, missed execution, multiple workers, DB failure) | Logic is covered by `test_reminder_retry.py`, `test_worker_health.py` and the existing `test_postgres_concurrency.py`/`test_scheduler.py`, but the live-process scenarios were not replayed. |
| `docker build`, `docker compose up`, scaled replicas, `/health/worker` in containers, read-only Redis container, nginx config (never started) | CI job `docker` performs a smoke test |
| `ruff check`, `ruff format --check`, `mypy app`, `pip-audit`, coverage figure | Configured in `pyproject.toml` and CI. Existing code was not run through ruff/mypy here; expect to run `ruff format .` once and possibly fix findings. No coverage threshold is set until a baseline is measured. |
| The frontend against the **real** backend | `E2E_API_URL=http://127.0.0.1:8000 python frontend/tests/e2e/run_e2e.py` (mock-only steps are skipped automatically) |
| Transitive dependency lock file | Needs network (`pip-compile`); direct dependencies are pinned. `PyJWT` was moved from 2.7.0 to 2.10.1 (not installed/tested here – existing JWT tests will exercise it). |

## What changed in this pass

| Area | Change | Files |
|---|---|---|
| JWT dependency | `PyJWT` 2.7.0 → 2.10.1 | `requirements.txt` |
| Rate limiting | Redis-backed fixed-window limiter (atomic Lua), per-IP + per-account login limits, registration and per-user API limits, `429` + `Retry-After`, fail-closed on auth / fail-open on general API, hashed keys, spoof-safe client IP (`TRUSTED_PROXY_COUNT`), production requires Redis | `app/core/rate_limit.py`, `app/services/rate_limit_service.py`, `app/api/routes/auth.py`, `app/api/deps.py`, `app/core/config.py` |
| Stored XSS vector | `job_url` / `meeting_link` accepted `javascript:` etc.; now absolute http(s) only (server) and never rendered otherwise (client) | `app/core/urls.py`, `app/schemas/*` |
| Large requests | 413 before parsing (declared and streamed size) + security headers | `app/core/security_middleware.py`, `app/main.py` |
| Reminder reliability | Retry with exponential backoff, dead-letter state, failure recording in its own transaction, re-arm on reschedule/re-open; heartbeat table + file, worker `--healthcheck`, `/health/worker` | `app/services/reminder_service.py`, `app/services/worker_service.py`, `app/scheduler.py`, `app/worker.py`, migration `0003` |
| Data integrity audit | SQL audit for cross-user rows and status/history drift | `app/db/integrity.py` |
| Seed + perf tooling | Deterministic realistic seed with production/reset guards; perf harness | `app/db/seed_data.py`, `app/db/seed.py`, `scripts/perf_check.py` |
| Frontend | Complete SPA (see README §10a) | `frontend/` |
| Deployment | Redis service, nginx frontend with CSP + same-origin proxy, worker healthcheck, new env vars | `docker-compose.yml`, `frontend/Dockerfile`, `frontend/nginx.conf`, `.env.example` |
| CI | ruff, format, mypy, tests (SQLite + PostgreSQL + Redis), Alembic round-trip, seed/audit/perf, pip-audit, frontend lint/test/build/E2E, Docker smoke test | `.github/workflows/ci.yml`, `pyproject.toml` |

Defects found by the new tests while building this pass (all fixed): the client displayed server `detail` text for 5xx responses
(`frontend/js/api.js`); inline `style=""` attributes were blocked by the strict CSP (charts/bars), found only after enforcing the production CSP
in the dev server; the donut chart overflowed its viewBox and was clipped; the reminder filter label "Pending" misdescribed `is_completed=false`.

## Known limitations (honest list)

* Cross-user consistency of child rows is enforced by the services and *audited* (`app.db.integrity`), not by composite foreign keys; changing
  that safely needs a data-checked migration plus relationship rework and was not attempted without being able to run PostgreSQL.
* No refresh tokens or server-side revocation: a stolen access token is valid until it expires (default 60 min). Disabled/deleted users are rejected on every request.
* Registration reveals whether an e-mail is registered (409); login does not. The login/registration limits mitigate enumeration at scale.
* The access token is kept in `sessionStorage` (cleared when the tab closes). The strict CSP and the XSS-safe rendering reduce, but do not remove, the exposure compared with an HttpOnly cookie.
* `/health/worker` and its counters are unauthenticated (counts only, no personal data).
* Application search uses `LIKE '%term%'` (no trigram index); fine for thousands of rows, measure before relying on it for millions.

## Production-readiness score: **55 / 100**

Strong, reviewed design and a large amount of executed frontend/logic verification, but the most important gates (backend suite on the
new code, migration 0003 on PostgreSQL, Redis, containers, restart scenarios, measured performance) have **not** been run, so the project
must not be called production-ready yet. Expect the score to move to ~85 when `scripts/run_all_checks.sh` and the CI job `docker` pass; remaining
gaps then are the limitations above and the absence of an external security review.
