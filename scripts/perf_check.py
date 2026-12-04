"""Measure API latency, SQL statements per request and memory on a seeded database.

    python -m app.db.seed --count 10000 --replace
    python scripts/perf_check.py --email seed-42-0001@example.test --password 'SeedPass123!' --runs 20

Uses the real FastAPI app in-process (TestClient). Prints a table and writes perf_report.json.
Nothing here is estimated: every number comes from the run.
"""
import argparse
import json
import os
import resource
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import event  # noqa: E402

from app.db.session import engine  # noqa: E402
from app.main import app  # noqa: E402

ENDPOINTS = [
    "/api/v1/applications?page_size=50", "/api/v1/applications?page=10&page_size=50&sort_by=company_name&order=asc",
    "/api/v1/applications?q=engineer&page_size=50", "/api/v1/applications?status=interviewing&page_size=50",
    "/api/v1/interviews?limit=50", "/api/v1/reminders?limit=50", "/api/v1/notifications?limit=50",
    "/api/v1/notifications/unread-count", "/api/v1/dashboard/summary", "/api/v1/dashboard/statistics",
    "/api/v1/dashboard/timeline", "/api/v1/dashboard/sources", "/api/v1/dashboard/upcoming",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--out", default="perf_report.json")
    args = ap.parse_args()

    statements = []

    @event.listens_for(engine, "before_cursor_execute")
    def _count(conn, cursor, statement, params, context, executemany):
        statements.append(statement)

    client = TestClient(app)
    r = client.post("/api/v1/auth/login/json", json={"email": args.email, "password": args.password})
    if r.status_code != 200:
        print("login failed:", r.status_code)
        return 1
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    rows, failed = [], False
    for path in ENDPOINTS:
        times, queries, size = [], [], 0
        for _ in range(args.runs):
            statements.clear()
            t0 = time.perf_counter()
            resp = client.get(path, headers=headers)
            times.append((time.perf_counter() - t0) * 1000)
            queries.append(len(statements))
            size = len(resp.content)
            if resp.status_code != 200:
                failed = True
                print("FAIL", path, resp.status_code)
        times.sort()
        rows.append({"endpoint": path, "median_ms": round(statistics.median(times), 1),
                     "p95_ms": round(times[min(len(times) - 1, int(len(times) * 0.95))], 1),
                     "max_ms": round(times[-1], 1), "sql_statements": max(queries), "response_bytes": size})
    peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 if sys.platform != "darwin" else 1024 * 1024)
    print(f"{'endpoint':62} {'median':>8} {'p95':>8} {'max':>8} {'SQL':>4} {'bytes':>8}")
    for x in rows:
        print(f"{x['endpoint']:62} {x['median_ms']:8} {x['p95_ms']:8} {x['max_ms']:8} {x['sql_statements']:4} {x['response_bytes']:8}")
    print(f"peak RSS: {peak_mb:.0f} MB")
    with open(args.out, "w") as fh:
        json.dump({"runs": args.runs, "peak_rss_mb": round(peak_mb), "endpoints": rows}, fh, indent=2)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
