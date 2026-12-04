#!/usr/bin/env bash
# Runs every gate locally. Needs: Python 3.12, Node >= 22, PostgreSQL + Redis (see TEST_* variables), optional Docker.
#   TEST_DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/job_tracker_test \
#   TEST_REDIS_URL=redis://localhost:6379/0 ./scripts/run_all_checks.sh
set -euo pipefail
cd "$(dirname "$0")/.."
pip install -q -r requirements-dev.txt
ruff check . && ruff format --check . && mypy app
python -m compileall -q app migrations scripts
python scripts_run_unit.py
pytest --cov --cov-report=term-missing
if [ -n "${TEST_DATABASE_URL:-}" ]; then
  export ENVIRONMENT=development DATABASE_URL="$TEST_DATABASE_URL" RATE_LIMIT_ENABLED=false
  python -m app.db.migrate && alembic downgrade base && python -m app.db.migrate && alembic check
  python -m app.db.seed --count 1000 --replace && python -m app.db.integrity
  python scripts/perf_check.py --email seed-42-0001@example.test --password 'SeedPass123!' --runs 10
fi
pip-audit -r requirements.txt
(cd frontend && npm run lint && npm test && npm run build)
(cd frontend && python tests/e2e/run_e2e.py)
if command -v docker >/dev/null; then docker build --target runtime -t job-tracker-api:check . && docker build -t job-tracker-frontend:check frontend; fi
echo "ALL CHECKS PASSED"
