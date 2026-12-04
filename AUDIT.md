# Audit log – Job Tracker API

> **Update:** the "no built-in rate limiting" limitation listed below has since been addressed (Redis-backed limiter). See [VERIFICATION.md](VERIFICATION.md) for the second pass and for what is still unverified.

Every finding was reproduced (or proven by a failing test) **before** it was fixed. "Proof" = the new
test fails on the original code and passes now (verified by running the new tests against the v1 snapshot).

| # | Sev. | Area | Finding (original behaviour) | Fix | Regression test |
|---|------|------|------------------------------|-----|-----------------|
| 1 | High | Security | A 422 response **echoed the submitted password** (`input` field) back to the client / proxy logs | Custom validation handler returns only `loc/msg/type` | `test_validation_error_does_not_echo_submitted_password` |
| 2 | High | Config | Insecure fallbacks: default `SECRET_KEY`, default `postgres:postgres` DB URL, `CORS_ORIGINS=["*"]` in every environment | `ENVIRONMENT` (development/testing/production); production **refuses to start** without a strong unique `SECRET_KEY` (≥32 chars, not a known value), explicit `DATABASE_URL` (not default creds), explicit non-wildcard `CORS_ORIGINS`, `BCRYPT_ROUNDS ≥ 10`, `AUTO_CREATE_TABLES=false` | `tests/test_config.py` (17) |
| 3 | High | Concurrency | Overlapping-interview check was read-then-write: **8 of 8 concurrent overlapping requests succeeded** (and 4 of 4 concurrent reschedules into one slot) | Per-user transaction-scoped PostgreSQL advisory lock around check+write (create and update); `IntegrityError` mapped to 409 | `test_concurrent_overlapping_interviews_only_one_wins`, `test_concurrent_reschedules_cannot_create_overlap` |
| 4 | High | Concurrency | Reminder delivery was not claim-safe: concurrent workers/replicas produced **duplicate notifications**; the scheduler ran inside *every* API replica | Per-reminder transaction with `SELECT … FOR UPDATE SKIP LOCKED`; notification + `notified` flag commit atomically; unique `notifications.dedupe_key`; dedicated `worker` service; failures logged and retried | `test_concurrent_workers_never_duplicate_notifications`, `test_skip_locked_…`, `test_crash_after_claim_…`, `test_failed_delivery_…` |
| 5 | High | Concurrency | Concurrent registration with one email raised an **unhandled `IntegrityError` (500)** | Unique index kept; `IntegrityError` → rollback → 409 | `test_concurrent_registration_with_same_email_creates_one_user` |
| 6 | High | Database | Schema managed by `create_all()` only; no migrations, no upgrade path | Alembic (baseline `0001` = first-release schema, `0002` = hardening), `python -m app.db.migrate` (auto-baselines legacy DBs, advisory-locked), startup refuses an un-migrated schema in production | `tests/test_migrations.py` (11) |
| 7 | Med | Interviews | Editing an interview's notes/location **re-opened a completed reminder**; after the heads-up time had passed the same edit **deleted** the reminder | Reminder flags are only reset on a genuine reschedule | `test_editing_notes_or_location_does_not_reopen_completed_reminder`, `…_after_heads_up_reminder_fired_does_not_delete_it` |
| 8 | Med | Dashboard | Salary averages **mixed currencies** (e.g. EUR + INR → 500 050) | `salary_by_currency` list; no cross-currency averaging (no conversion implemented) | `test_salary_statistics_are_reported_per_currency` |
| 9 | Med | API contract | `PATCH {status: <same>}` returned 200 while `POST /status` returned 400; | Both return 400; validation happens before any mutation so a rejected PATCH changes nothing; field + status change commit atomically | `test_patch_with_unchanged_status_…`, `test_rejected_patch_changes_nothing` |
| 10 | Med | Validation | Whitespace-only `company_name`/`job_title` accepted on PATCH; currency `"123"` accepted; blank optional text stored as `""`; future `applied_date` accepted | `NonBlankStr`, `CurrencyCode` (3 ASCII letters, upper-cased), blank→`null`, date check | `tests/test_regressions.py` validation block |
| 11 | Med | Robustness | Out-of-range ints (ids, `salary_*`, `page`, huge datetimes) pass SQLite but **overflow PostgreSQL → 500** | Bounded `IdPath`, `le=MAX_INT`, paging caps, datetime year range → 422 | `test_out_of_range_ids_and_paging_return_422_not_500` (+3) |
| 12 | Med | Auth | JWT did not require `exp/iat/sub/type`; unknown-email login skipped bcrypt (timing oracle); failed logins unlogged | Required claims, fixed algorithm allow-list, dummy-hash verification, masked-email warning logs | `tests/test_security_hardening.py` |
| 13 | Med | Reliability | DB outage / unexpected errors produced raw 500s with default bodies | Handlers: `OperationalError`→503, stray `IntegrityError`→409, everything else→generic 500 (logged with traceback, never returned); session rolled back on error | `test_unexpected_exception_returns_generic_500` (+2) |
| 14 | Med | Deployment | Compose passed only some settings, default DB password, DB port published, no migration step, scheduler in every replica, no container hardening | `migrate` one-shot → `api` + `worker`; required secrets (`${VAR:?}`); all settings passed through; DB not published; API bound to 127.0.0.1; read-only FS, `cap_drop: ALL`, `no-new-privileges`; graceful stop periods | validated by script (see README "Verification") |
| 15 | Low | Interviews | Re-sending `status=cancelled` created another "cancelled" notification | Notify only on a real transition | `test_cancelling_twice_notifies_once` |
| 16 | Low | Ops | `/health` threw 500 when the DB was down | `/health` → 503 JSON; new `/health/live` | `test_health_reports_503_when_database_is_down` |
| 17 | Low | Performance | Dashboard loaded all history/applications into Python | SQL aggregation (`COUNT DISTINCT`, `GROUP BY`, windowed timeline) | dashboard suite |
| 18 | Low | Integrity | No DB-level guards for salary range/currency/duration, one reminder per interview | CHECK + UNIQUE constraints (migration `0002`) | `test_postgres_check_constraints_block_bad_rows`, `test_pg_rejects_duplicate_…` |
| 19 | Low | Quality | Unused imports | Removed | pyflakes clean |

## Intentional behaviour changes (API contract)
* `GET /dashboard/statistics`: `average_salary_min/max` **removed**, replaced by `salary_by_currency` (finding 8).
* `PATCH/PUT /applications/{id}` with `status` equal to the current status → **400** (was a silent 200) (finding 9).
* Stricter validation (findings 10, 11) returns 422 for inputs that were previously accepted.
* `/health` returns 503 (was 500) on DB failure.
* Production configuration is validated at startup (finding 2).

## Known limitations / unresolved (none critical)
* **No rate limiting / account lock-out** on `/auth/*`; put the API behind a proxy/WAF that provides it.
* **No refresh tokens or token revocation**: access tokens are valid until they expire (default 60 min).
* Registration answers 409 for an existing email (account enumeration is possible by design).
* The overlap guarantee is enforced by the application's advisory lock, not a DB exclusion constraint
  (that needs the `btree_gist` extension, which could not be verified in the test environment). Writes made
  directly in SQL bypass it.
* Interview-reminder time is fixed at `INTERVIEW_REMINDER_HOURS_BEFORE` (global, not per user).
* A permanently failing reminder is retried every tick (and logged) – there is no dead-letter/attempt cap.
* **Not verified in this environment:** `docker build`, `docker compose up` (no Docker available) – the compose
  file was validated structurally and its flow was replayed with real processes (see README).
  Only PostgreSQL 16.2 (bundled by `pgserver`) was exercised.
