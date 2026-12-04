"""MOCK of the Job Tracker REST API used ONLY to exercise the frontend in a real browser when the real
backend cannot run (no PostgreSQL/Docker). It reproduces the real contract: paths, methods, status codes,
pagination envelope, error formats, 401/409/422/429 behaviour. It is NOT the backend and proves nothing
about it. Run:  python3 tests/e2e/mock_api.py 8001
"""
import base64, hashlib, hmac, json, re, sys, time
from datetime import datetime, timedelta, timezone
from flask import Flask, jsonify, request

app = Flask(__name__)
SECRET = b"mock-secret"
S = {}


def reset():
    S.clear()
    S.update(users={}, apps={}, history=[], interviews={}, reminders={}, notes={}, seq=dict(user=0, app=0, hist=0, iv=0, rem=0, note=0), fail_logins=0)


reset()
now = lambda: datetime.now(timezone.utc)
iso = lambda d: d.isoformat().replace("+00:00", "Z")
parse = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))
nid = lambda k: S["seq"].__setitem__(k, S["seq"][k] + 1) or S["seq"][k]
b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def make_token(uid, ttl=3600):
    head, body = b64(b'{"alg":"HS256","typ":"JWT"}'), b64(json.dumps({"sub": str(uid), "exp": int(time.time()) + ttl, "iat": int(time.time()), "type": "access"}).encode())
    return f"{head}.{body}." + b64(hmac.new(SECRET, f"{head}.{body}".encode(), hashlib.sha256).digest())


def err(status, detail, headers=None):
    r = jsonify(detail=detail); r.status_code = status
    for k, v in (headers or {}).items(): r.headers[k] = v
    return r


def verr(field, msg):
    return err(422, [{"loc": ["body", field], "msg": f"Value error, {msg}", "type": "value_error"}])


def current():
    h = request.headers.get("Authorization", "")
    if not h.startswith("Bearer "): return None
    try:
        head, body, sig = h[7:].split(".")
        if not hmac.compare_digest(sig, b64(hmac.new(SECRET, f"{head}.{body}".encode(), hashlib.sha256).digest())): return None
        claims = json.loads(base64.urlsafe_b64decode(body + "=="))
        if claims["exp"] < time.time(): return None
        return S["users"].get(int(claims["sub"]))
    except Exception:
        return None


def auth(fn):
    def wrapper(*a, **k):
        u = current()
        if not u: return err(401, "Could not validate credentials", {"WWW-Authenticate": "Bearer"})
        request.user = u
        return fn(*a, **k)
    wrapper.__name__ = fn.__name__
    return wrapper


def deliver_due(uid):
    for r in S["reminders"].values():
        if r["user_id"] == uid and not r["notified"] and not r["is_completed"] and parse(r["remind_at"]) <= now():
            r["notified"] = True
            n = nid("note"); S["notes"][n] = dict(id=n, user_id=uid, type="reminder", title=r["title"], message=r["message"], application_id=r["application_id"], reminder_id=r["id"], is_read=False, created_at=iso(now()))


def out(d, hide=("user_id",)): return {k: v for k, v in d.items() if k not in hide}


# ---- test hooks --------------------------------------------------------------------------------
@app.post("/__test__/reset")
def _reset(): reset(); return "", 204
@app.post("/__test__/expire-tokens")
def _expire():
    global SECRET; SECRET = SECRET + b"x"; return "", 204


# ---- health -------------------------------------------------------------------------------------
@app.get("/health")
def health(): return jsonify(status="ok")


# ---- auth ---------------------------------------------------------------------------------------
@app.post("/api/v1/auth/register")
def register():
    b = request.get_json(silent=True) or {}
    pw = b.get("password", "")
    if len(pw) < 8 or not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw): return verr("password", "password must contain at least one letter and one digit")
    if any(u["email"] == b.get("email") for u in S["users"].values()): return err(409, "A user with this email already exists")
    uid = nid("user"); S["users"][uid] = dict(id=uid, email=b["email"], full_name=b["full_name"], is_active=True, created_at=iso(now()), pw=pw)
    return jsonify(out(S["users"][uid], ("pw",))), 201


@app.post("/api/v1/auth/login/json")
def login():
    b = request.get_json(silent=True) or {}
    S["fail_logins"] += 0
    if b.get("email") == "ratelimited@example.com": return err(429, "Too many requests. Please try again later.", {"Retry-After": "42"})
    u = next((u for u in S["users"].values() if u["email"] == b.get("email") and u["pw"] == b.get("password")), None)
    if not u: return err(401, "Incorrect email or password")
    return jsonify(access_token=make_token(u["id"]), token_type="bearer", expires_in=3600)


@app.get("/api/v1/auth/me")
@auth
def me(): return jsonify(out(request.user, ("pw",)))


# ---- applications -------------------------------------------------------------------------------
STATUSES = ["wishlist", "applied", "screening", "interviewing", "offer", "accepted", "rejected", "withdrawn"]


def add_history(aid, old, new, note=None):
    S["history"].append(dict(id=nid("hist"), application_id=aid, old_status=old, new_status=new, note=note, changed_at=iso(now())))


def app_in(uid, aid):
    a = S["apps"].get(aid); return a if a and a["user_id"] == uid else None


@app.post("/api/v1/applications")
@auth
def app_create():
    b = request.get_json(silent=True) or {}
    if not str(b.get("company_name", "")).strip() or not str(b.get("job_title", "")).strip(): return verr("company_name", "must not be blank")
    if b.get("job_url") and not re.match(r"^https?://", b["job_url"], re.I): return verr("job_url", "URL must be an absolute http:// or https:// address")
    aid = nid("app"); ts = iso(now())
    a = dict(id=aid, user_id=request.user["id"], company_name=None, job_title=None, job_url=None, location=None, job_type=None, source=None, salary_min=None, salary_max=None, currency="USD", status="applied", applied_date=None, contact_name=None, contact_email=None, notes=None, created_at=ts, updated_at=ts)
    a.update({k: v for k, v in b.items() if k in a and k not in ("id", "user_id")}); S["apps"][aid] = a
    add_history(aid, None, a["status"], "Application created")
    return jsonify(out(a)), 201


@app.get("/api/v1/applications")
@auth
def app_list():
    q = request.args; items = [a for a in S["apps"].values() if a["user_id"] == request.user["id"]]
    if q.get("status"): items = [a for a in items if a["status"] == q["status"]]
    if q.get("job_type"): items = [a for a in items if a["job_type"] == q["job_type"]]
    if q.get("q"): t = q["q"].lower(); items = [a for a in items if t in a["company_name"].lower() or t in a["job_title"].lower()]
    key = q.get("sort_by", "created_at"); items.sort(key=lambda a: (a.get(key) or "", a["id"]), reverse=q.get("order", "desc") == "desc")
    size, page = int(q.get("page_size", 20)), int(q.get("page", 1)); total = len(items); pages = max((total + size - 1) // size, 0)
    return jsonify(items=[out(a) for a in items[(page - 1) * size: page * size]], total=total, page=page, page_size=size, pages=pages)


@app.route("/api/v1/applications/<int:aid>", methods=["GET", "PATCH", "PUT", "DELETE"])
@auth
def app_one(aid):
    a = app_in(request.user["id"], aid)
    if not a: return err(404, "Application not found")
    if request.method == "GET": return jsonify(out(a))
    if request.method == "DELETE":
        S["apps"].pop(aid); S["interviews"] = {k: v for k, v in S["interviews"].items() if v["application_id"] != aid}
        S["reminders"] = {k: v for k, v in S["reminders"].items() if v["application_id"] != aid}; S["history"] = [h for h in S["history"] if h["application_id"] != aid]
        return "", 204
    b = request.get_json(silent=True) or {}
    if b.get("job_url") and not re.match(r"^https?://", b["job_url"], re.I): return verr("job_url", "URL must be an absolute http:// or https:// address")
    if "company_name" in b and not str(b["company_name"] or "").strip(): return verr("company_name", "must not be blank")
    old = a["status"]; a.update({k: v for k, v in b.items() if k in a and k not in ("id", "user_id")}); a["updated_at"] = iso(now())
    if a["status"] != old: add_history(aid, old, a["status"], b.get("status_note"))
    return jsonify(out(a))


@app.post("/api/v1/applications/<int:aid>/status")
@auth
def app_status(aid):
    a = app_in(request.user["id"], aid)
    if not a: return err(404, "Application not found")
    b = request.get_json(silent=True) or {}
    if b.get("status") not in STATUSES: return verr("status", "invalid status")
    if b["status"] == a["status"]: return err(400, f"Application is already in status '{a['status']}'")
    add_history(aid, a["status"], b["status"], b.get("note")); a["status"] = b["status"]; a["updated_at"] = iso(now())
    return jsonify(out(a))


@app.get("/api/v1/applications/<int:aid>/history")
@auth
def app_history(aid):
    if not app_in(request.user["id"], aid): return err(404, "Application not found")
    return jsonify(sorted([h for h in S["history"] if h["application_id"] == aid], key=lambda h: -h["id"]))


# ---- interviews ---------------------------------------------------------------------------------
def iv_out(i): d = out(i); d["end_time"] = iso(parse(i["scheduled_at"]) + timedelta(minutes=i["duration_minutes"])); return d


def conflict(uid, start, mins, skip=None):
    end = start + timedelta(minutes=mins)
    for i in S["interviews"].values():
        if i["user_id"] == uid and i["id"] != skip and i["status"] == "scheduled":
            s = parse(i["scheduled_at"]); e = s + timedelta(minutes=i["duration_minutes"])
            if start < e and s < end: return i
    return None


@app.route("/api/v1/applications/<int:aid>/interviews", methods=["GET", "POST"])
@auth
def app_interviews(aid):
    if not app_in(request.user["id"], aid): return err(404, "Application not found")
    if request.method == "GET": return jsonify([iv_out(i) for i in sorted(S["interviews"].values(), key=lambda i: i["scheduled_at"]) if i["application_id"] == aid])
    b = request.get_json(silent=True) or {}
    try: start = parse(b["scheduled_at"])
    except Exception: return verr("scheduled_at", "invalid datetime")
    mins = int(b.get("duration_minutes", 60))
    if not 0 < mins <= 1440: return verr("duration_minutes", "must be between 1 and 1440")
    if b.get("meeting_link") and not re.match(r"^https?://", b["meeting_link"], re.I): return verr("meeting_link", "URL must be an absolute http:// or https:// address")
    c = conflict(request.user["id"], start, mins)
    if c: return err(409, f"Time slot overlaps with interview #{c['id']} ({c['scheduled_at']})")
    iid = nid("iv"); ts = iso(now())
    S["interviews"][iid] = dict(id=iid, user_id=request.user["id"], application_id=aid, interview_type=b.get("interview_type", "other"), status="scheduled", scheduled_at=iso(start), duration_minutes=mins, location=b.get("location"), meeting_link=b.get("meeting_link"), interviewer_name=b.get("interviewer_name"), notes=b.get("notes"), feedback=None, created_at=ts, updated_at=ts)
    return jsonify(iv_out(S["interviews"][iid])), 201


@app.get("/api/v1/interviews")
@auth
def iv_list():
    q = request.args; items = [i for i in S["interviews"].values() if i["user_id"] == request.user["id"]]
    if q.get("status"): items = [i for i in items if i["status"] == q["status"]]
    if q.get("upcoming_only") == "true": items = [i for i in items if i["status"] == "scheduled" and parse(i["scheduled_at"]) >= now()]
    items.sort(key=lambda i: i["scheduled_at"]); off, lim = int(q.get("offset", 0)), int(q.get("limit", 100))
    return jsonify([iv_out(i) for i in items[off: off + lim]])


@app.route("/api/v1/interviews/<int:iid>", methods=["GET", "PATCH", "PUT", "DELETE"])
@auth
def iv_one(iid):
    i = S["interviews"].get(iid)
    if not i or i["user_id"] != request.user["id"]: return err(404, "Interview not found")
    if request.method == "GET": return jsonify(iv_out(i))
    if request.method == "DELETE": S["interviews"].pop(iid); return "", 204
    b = request.get_json(silent=True) or {}
    start = parse(b.get("scheduled_at", i["scheduled_at"])); mins = int(b.get("duration_minutes", i["duration_minutes"])); st = b.get("status", i["status"])
    if st == "scheduled" and conflict(request.user["id"], start, mins, skip=iid): return err(409, "Time slot overlaps with another interview")
    i.update({k: v for k, v in b.items() if k in i and k not in ("id", "user_id")}); i["scheduled_at"] = iso(start); i["updated_at"] = iso(now())
    return jsonify(iv_out(i))


# ---- reminders ----------------------------------------------------------------------------------
rem_out = lambda r: out(r) | dict(attempts=0, failed_at=None)


@app.route("/api/v1/reminders", methods=["GET", "POST"])
@auth
def rem_coll():
    uid = request.user["id"]
    if request.method == "POST":
        b = request.get_json(silent=True) or {}
        if not str(b.get("title", "")).strip(): return verr("title", "must not be blank")
        try: when = iso(parse(b["remind_at"]))
        except Exception: return verr("remind_at", "invalid datetime")
        if b.get("application_id") and not app_in(uid, b["application_id"]): return err(404, "Application not found")
        rid = nid("rem"); ts = iso(now())
        S["reminders"][rid] = dict(id=rid, user_id=uid, application_id=b.get("application_id"), interview_id=None, title=b["title"].strip(), message=b.get("message"), remind_at=when, is_completed=False, notified=False, created_at=ts, updated_at=ts)
        return jsonify(rem_out(S["reminders"][rid])), 201
    q = request.args; items = [r for r in S["reminders"].values() if r["user_id"] == uid]
    if q.get("is_completed"): items = [r for r in items if r["is_completed"] == (q["is_completed"] == "true")]
    items.sort(key=lambda r: r["remind_at"]); off, lim = int(q.get("offset", 0)), int(q.get("limit", 100))
    return jsonify([rem_out(r) for r in items[off: off + lim]])


@app.post("/api/v1/reminders/check-due")
@auth
def rem_check(): deliver_due(request.user["id"]); return jsonify(detail="ok")


@app.route("/api/v1/reminders/<int:rid>", methods=["GET", "PATCH", "PUT", "DELETE"])
@auth
def rem_one(rid):
    r = S["reminders"].get(rid)
    if not r or r["user_id"] != request.user["id"]: return err(404, "Reminder not found")
    if request.method == "GET": return jsonify(rem_out(r))
    if request.method == "DELETE": S["reminders"].pop(rid); return "", 204
    b = request.get_json(silent=True) or {}
    if "remind_at" in b and iso(parse(b["remind_at"])) != r["remind_at"]: r["notified"] = False; b["remind_at"] = iso(parse(b["remind_at"]))
    r.update({k: v for k, v in b.items() if k in ("title", "message", "remind_at", "is_completed")}); r["updated_at"] = iso(now())
    return jsonify(rem_out(r))


# ---- notifications ------------------------------------------------------------------------------
@app.get("/api/v1/notifications")
@auth
def note_list():
    uid = request.user["id"]; deliver_due(uid); q = request.args
    items = sorted([n for n in S["notes"].values() if n["user_id"] == uid and (q.get("unread_only") != "true" or not n["is_read"])], key=lambda n: -n["id"])
    off, lim = int(q.get("offset", 0)), int(q.get("limit", 50)); return jsonify([out(n) for n in items[off: off + lim]])


@app.get("/api/v1/notifications/unread-count")
@auth
def note_count(): uid = request.user["id"]; deliver_due(uid); return jsonify(unread=sum(1 for n in S["notes"].values() if n["user_id"] == uid and not n["is_read"]))


@app.post("/api/v1/notifications/read-all")
@auth
def note_all():
    for n in S["notes"].values():
        if n["user_id"] == request.user["id"]: n["is_read"] = True
    return jsonify(detail="All notifications marked as read")


@app.patch("/api/v1/notifications/<int:nid_>/read")
@auth
def note_read(nid_):
    n = S["notes"].get(nid_)
    if not n or n["user_id"] != request.user["id"]: return err(404, "Notification not found")
    n["is_read"] = True; return jsonify(out(n))


@app.delete("/api/v1/notifications/<int:nid_>")
@auth
def note_del(nid_):
    n = S["notes"].get(nid_)
    if not n or n["user_id"] != request.user["id"]: return err(404, "Notification not found")
    S["notes"].pop(nid_); return "", 204


# ---- dashboard ----------------------------------------------------------------------------------
@app.get("/api/v1/dashboard/summary")
@auth
def d_summary():
    uid = request.user["id"]; deliver_due(uid); apps = [a for a in S["apps"].values() if a["user_id"] == uid]
    by = {}; [by.__setitem__(a["status"], by.get(a["status"], 0) + 1) for a in apps]
    sub = [a for a in apps if a["status"] != "wishlist"]
    return jsonify(total_applications=len(apps), active_applications=sum(1 for a in apps if a["status"] not in ("accepted", "rejected", "withdrawn")), by_status=by,
                   upcoming_interviews=sum(1 for i in S["interviews"].values() if i["user_id"] == uid and i["status"] == "scheduled" and parse(i["scheduled_at"]) >= now()),
                   pending_reminders=sum(1 for r in S["reminders"].values() if r["user_id"] == uid and not r["is_completed"] and not r["notified"]),
                   unread_notifications=sum(1 for n in S["notes"].values() if n["user_id"] == uid and not n["is_read"]),
                   response_rate=0.0, interview_rate=0.0, offer_rate=0.0)


@app.get("/api/v1/dashboard/statistics")
@auth
def d_stats():
    uid = request.user["id"]; apps = [a for a in S["apps"].values() if a["user_id"] == uid]; ivs = [i for i in S["interviews"].values() if i["user_id"] == uid]
    return jsonify(funnel=[dict(stage=s, count=sum(1 for a in apps if a["status"] == s)) for s in STATUSES[1:6]], average_days_to_first_response=None, total_interviews=len(ivs), completed_interviews=sum(1 for i in ivs if i["status"] == "completed"), interviews_by_type={}, salary_by_currency=[])


@app.get("/api/v1/dashboard/timeline")
@auth
def d_timeline(): return jsonify([dict(month=now().strftime("%Y-%m"), applications=sum(1 for a in S["apps"].values() if a["user_id"] == request.user["id"]))])


@app.get("/api/v1/dashboard/sources")
@auth
def d_sources():
    c = {}
    for a in S["apps"].values():
        if a["user_id"] == request.user["id"] and a["source"]: c[a["source"]] = c.get(a["source"], 0) + 1
    return jsonify([dict(source=k, count=v) for k, v in sorted(c.items(), key=lambda kv: -kv[1])])


@app.get("/api/v1/dashboard/upcoming")
@auth
def d_upcoming():
    uid = request.user["id"]; end = now() + timedelta(days=int(request.args.get("days", 7)))
    return jsonify(interviews=[iv_out(i) for i in S["interviews"].values() if i["user_id"] == uid and i["status"] == "scheduled" and now() <= parse(i["scheduled_at"]) <= end],
                   reminders=[rem_out(r) for r in S["reminders"].values() if r["user_id"] == uid and not r["is_completed"] and now() <= parse(r["remind_at"]) <= end])


if __name__ == "__main__":
    app.run("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8001, threaded=True)
