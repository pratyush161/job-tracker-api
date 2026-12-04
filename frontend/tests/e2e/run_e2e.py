"""Browser end-to-end tests of the real frontend (Chromium via Playwright).

By default the UI talks to tests/e2e/mock_api.py through serve_dev.py (same-origin proxy). To run the
SAME checks against the real backend set E2E_API_URL=http://127.0.0.1:8000 (mock-only hooks such as
/__test__/* and the rate-limit e-mail are then skipped).

    python3 tests/e2e/run_e2e.py
"""
import json, os, subprocess, sys, time, traceback, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).parent
FRONTEND = HERE.parent.parent
UI = "http://127.0.0.1:5173"
REAL = os.environ.get("E2E_API_URL")
API = REAL or "http://127.0.0.1:8001"
results = []


def call(method, path, body=None, token=None):
    req = urllib.request.Request(UI + path, method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token: req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read(); return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, None


def check(name):
    def deco(fn):
        t0 = time.time()
        try:
            fn(); results.append((name, True, "")); print(f"PASS  {name}  ({time.time()-t0:.1f}s)")
        except Exception as e:
            results.append((name, False, repr(e))); print(f"FAIL  {name}\n      {e!r}"); traceback.print_exc(limit=3)
        return fn
    return deco


def iso_local(dt): return dt.strftime("%Y-%m-%dT%H:%M")


def main():
    procs = []
    if not REAL:
        procs.append(subprocess.Popen([sys.executable, str(HERE / "mock_api.py"), "8001"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    env = dict(os.environ, API_URL=API)
    procs.append(subprocess.Popen([sys.executable, str(FRONTEND / "serve_dev.py"), "5173"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    for _ in range(50):
        try: urllib.request.urlopen(UI + "/health", timeout=1); break
        except Exception: time.sleep(0.2)
    else: raise SystemExit("servers did not start")
    if not REAL: call("POST", "/__test__/reset")

    email, pw = f"e2e{int(time.time())}@example.com", "Password123"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 900}); ctx.set_default_timeout(8000)
        page = ctx.new_page()
        console_errors, bad_responses = [], []
        page.on("console", lambda m: console_errors.append(f"{m.text} @ {m.location.get('url','')}") if m.type == "error" else None)
        page.on("pageerror", lambda e: console_errors.append(str(e)))
        page.on("response", lambda r: bad_responses.append((r.status, r.url)) if r.status >= 500 else None)
        S = {}

        @check("01 unauthenticated visit to a protected page redirects to login")
        def _():
            page.goto(UI + "/#/applications"); expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
            assert "next=%2Fapplications" in page.url

        @check("02 registration validates input client-side (weak password, mismatch, bad email)")
        def _():
            page.goto(UI + "/#/register")
            page.get_by_label("Full name").fill("E2E User"); page.get_by_label("Email").fill("not-an-email")
            page.get_by_label("Password", exact=True).fill("short"); page.get_by_label("Confirm password").fill("different")
            page.get_by_role("button", name="Create account").click()
            expect(page.get_by_text("Enter a valid email address")).to_be_visible()
            expect(page.get_by_text("Password must be at least 8 characters")).to_be_visible()
            expect(page.get_by_text("Passwords do not match")).to_be_visible()
            assert "register" in page.url

        @check("03 register a new user -> signed in on the dashboard")
        def _():
            page.get_by_label("Email").fill(email); page.get_by_label("Password", exact=True).fill(pw); page.get_by_label("Confirm password").fill(pw)
            page.get_by_role("button", name="Create account").click()
            expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
            expect(page.get_by_test_id("user-name")).to_have_text("E2E User")
            assert page.evaluate("sessionStorage.getItem('jt.token')")
            assert not page.evaluate("localStorage.length")  # token only in sessionStorage

        @check("04 duplicate registration shows a clear conflict message")
        def _():
            ctx2 = browser.new_context(); pg = ctx2.new_page(); pg.goto(UI + "/#/register")
            pg.get_by_label("Full name").fill("Dup"); pg.get_by_label("Email").fill(email)
            pg.get_by_label("Password", exact=True).fill(pw); pg.get_by_label("Confirm password").fill(pw)
            pg.get_by_role("button", name="Create account").click()
            expect(pg.get_by_text("An account with this email already exists")).to_be_visible(); ctx2.close()

        @check("05 logout, then login with wrong password fails, correct password works")
        def _():
            page.get_by_test_id("logout").click(); expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
            assert page.evaluate("sessionStorage.getItem('jt.token')") is None
            page.get_by_label("Email").fill(email); page.get_by_label("Password").fill("Wrong12345"); page.get_by_role("button", name="Sign in").click()
            expect(page.get_by_text("Incorrect email or password.")).to_be_visible()
            page.get_by_label("Password").fill(pw); page.get_by_role("button", name="Sign in").click()
            expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()

        @check("06 dashboard of a new user shows zeros and empty states")
        def _():
            expect(page.get_by_test_id("stat-total-applications")).to_have_text("0")
            expect(page.get_by_text("No applications yet.")).to_be_visible()

        @check("07 create application: validation errors, then success; row appears")
        def _():
            page.get_by_role("link", name="Applications").click(); expect(page.get_by_text("No applications yet")).to_be_visible()
            page.get_by_test_id("new-application").click()
            dlg = page.get_by_role("dialog"); expect(dlg).to_be_visible()
            dlg.get_by_role("button", name="Create application").click()
            expect(dlg.get_by_text("Company is required")).to_be_visible(); expect(dlg.get_by_text("Job title is required")).to_be_visible()
            dlg.get_by_label("Company *").fill("Acme Corp"); dlg.get_by_label("Job title *").fill("Backend Engineer")
            dlg.get_by_label("Job posting URL").fill("javascript:alert(1)"); dlg.get_by_label("Salary min").fill("200"); dlg.get_by_label("Salary max").fill("100")
            dlg.get_by_role("button", name="Create application").click()
            expect(dlg.get_by_text("URL must start with http:// or https://")).to_be_visible(); expect(dlg.get_by_text("Maximum salary must be at least the minimum")).to_be_visible()
            dlg.get_by_label("Job posting URL").fill("https://acme.example/jobs/1"); dlg.get_by_label("Salary min").fill("100000"); dlg.get_by_label("Salary max").fill("150000")
            dlg.get_by_label("Source").fill("LinkedIn")
            dlg.get_by_role("button", name="Create application").click()
            expect(page.get_by_text("Application created")).to_be_visible()
            expect(page.get_by_test_id("application-row")).to_have_count(1); expect(page.get_by_role("link", name="Acme Corp")).to_be_visible()

        @check("08 edit application")
        def _():
            page.get_by_role("button", name="Edit Acme Corp").click()
            dlg = page.get_by_role("dialog"); dlg.get_by_label("Company *").fill("Acme Corporation"); dlg.get_by_label("Location").fill("Remote")
            dlg.get_by_role("button", name="Save changes").click()
            expect(page.get_by_text("Application updated")).to_be_visible(); expect(page.get_by_role("link", name="Acme Corporation")).to_be_visible()

        @check("09 change status on the detail page and see it in the history")
        def _():
            page.get_by_role("link", name="Acme Corporation").click(); expect(page.get_by_role("heading", name="Acme Corporation – Backend Engineer")).to_be_visible()
            page.get_by_label("Change status").select_option("screening"); page.get_by_label("Note (optional)").fill("Recruiter call booked")
            page.get_by_role("button", name="Update status").click(); expect(page.get_by_text("Status updated")).to_be_visible()
            hist = page.get_by_test_id("history"); expect(hist.get_by_text("Applied → Screening")).to_be_visible(); expect(hist.get_by_text("Recruiter call booked")).to_be_visible()
            expect(hist.get_by_text("Created as Applied")).to_be_visible()
            S["detail_url"] = page.url

        @check("10 schedule an interview; overlapping slot is rejected with a conflict message")
        def _():
            start = (datetime.now() + timedelta(days=3)).replace(hour=10, minute=0, second=0, microsecond=0)
            page.get_by_test_id("schedule-interview").click(); dlg = page.get_by_role("dialog")
            dlg.get_by_label("Date & time *").fill(iso_local(start)); dlg.get_by_label("Meeting link").fill("https://meet.example/abc")
            dlg.get_by_role("button", name="Schedule interview").click(); expect(page.get_by_text("Interview scheduled")).to_be_visible()
            expect(page.get_by_text("60 min")).to_be_visible()
            page.get_by_test_id("schedule-interview").click(); dlg = page.get_by_role("dialog")
            dlg.get_by_label("Date & time *").fill(iso_local(start + timedelta(minutes=30)))
            dlg.get_by_role("button", name="Schedule interview").click()
            expect(dlg.get_by_text("Scheduling conflict")).to_be_visible()
            dlg.get_by_label("Date & time *").fill(iso_local(start + timedelta(hours=2))); dlg.get_by_role("button", name="Schedule interview").click()
            expect(page.get_by_text("Interview scheduled").first).to_be_visible()

        @check("11 interviews page: list, mark completed, cancel (with confirmation), reschedule, delete")
        def _():
            page.get_by_role("link", name="Interviews").click(); rows = page.get_by_test_id("interview-row"); expect(rows).to_have_count(2)
            rows.first.get_by_role("button", name="Mark completed").click(); expect(page.get_by_text("Marked as completed")).to_be_visible()
            rows.last.get_by_role("button", name="Cancel", exact=True).click(); page.get_by_test_id("confirm-ok").click()
            expect(page.get_by_text("Interview cancelled")).to_be_visible()
            page.get_by_label("Filter by status").select_option("cancelled"); expect(page.get_by_test_id("interview-row")).to_have_count(1)
            page.get_by_label("Filter by status").select_option("completed"); expect(page.get_by_test_id("interview-row")).to_have_count(1)
            page.get_by_label("Filter by status").select_option(""); page.get_by_test_id("interview-row").first.get_by_role("button", name="Edit / reschedule").click()
            dlg = page.get_by_role("dialog"); dlg.get_by_label("Interviewer").fill("Dana Scully"); dlg.get_by_role("button", name="Save changes").click()
            expect(page.get_by_text("Interview updated")).to_be_visible(); expect(page.get_by_text("Interviewer: Dana Scully")).to_be_visible()
            page.get_by_test_id("interview-row").last.get_by_role("button", name="Delete").click(); page.get_by_test_id("confirm-ok").click()
            expect(page.get_by_text("Interview deleted")).to_be_visible(); expect(page.get_by_test_id("interview-row")).to_have_count(1)

        @check("12 standalone interview scheduling uses the application search picker")
        def _():
            page.get_by_test_id("new-interview").click(); dlg = page.get_by_role("dialog")
            dlg.get_by_role("button", name="Schedule interview").click(); expect(dlg.get_by_text("Choose an application")).to_be_visible()
            dlg.get_by_label("Search applications").fill("acme"); dlg.get_by_role("button", name="Acme Corporation – Backend Engineer").click()
            expect(dlg.get_by_text("Selected: Acme Corporation")).to_be_visible()
            when = (datetime.now() + timedelta(days=9)).replace(hour=14, minute=0)
            dlg.get_by_label("Date & time *").fill(iso_local(when)); dlg.get_by_role("button", name="Schedule interview").click()
            expect(page.get_by_text("Interview scheduled")).to_be_visible(); expect(page.get_by_test_id("interview-row")).to_have_count(2)

        @check("13 create a reminder that is already due -> notification with unread badge")
        def _():
            page.get_by_role("link", name="Reminders").click(); expect(page.get_by_text("No reminders")).to_be_visible()
            page.get_by_test_id("new-reminder").click(); dlg = page.get_by_role("dialog")
            dlg.get_by_role("button", name="Create reminder").click(); expect(dlg.get_by_text("Title is required")).to_be_visible()
            dlg.get_by_label("Title *").fill("Send thank-you email"); dlg.get_by_label("Remind me at *").fill(iso_local(datetime.now() - timedelta(minutes=5)))
            dlg.get_by_label("Search applications").fill("acme"); dlg.get_by_role("button", name="Acme Corporation – Backend Engineer").click()
            dlg.get_by_role("button", name="Create reminder").click(); expect(page.get_by_text("Reminder created")).to_be_visible()
            page.get_by_test_id("new-reminder").click(); dlg = page.get_by_role("dialog")
            dlg.get_by_label("Title *").fill("Prepare questions"); dlg.get_by_label("Remind me at *").fill(iso_local(datetime.now() + timedelta(days=2)))
            dlg.get_by_role("button", name="Create reminder").click(); expect(page.get_by_test_id("reminder-row")).to_have_count(2)
            page.reload(); expect(page.get_by_test_id("unread-badge")).to_have_text("1")

        @check("14 reminders: complete, re-open, reschedule, filter, delete")
        def _():
            row = page.get_by_test_id("reminder-row").filter(has_text="Prepare questions")
            row.get_by_role("button", name="Complete").click(); expect(page.get_by_text("Reminder completed")).to_be_visible()
            page.get_by_label("Filter reminders").select_option("completed"); expect(page.get_by_test_id("reminder-row")).to_have_count(1)
            page.get_by_test_id("reminder-row").get_by_role("button", name="Re-open").click(); expect(page.get_by_text("Reminder re-opened")).to_be_visible()
            page.get_by_label("Filter reminders").select_option("pending"); expect(page.get_by_test_id("reminder-row")).to_have_count(2)
            page.get_by_label("Filter reminders").select_option(""); row = page.get_by_test_id("reminder-row").filter(has_text="Prepare questions")
            row.get_by_role("button", name="Edit / reschedule").click(); dlg = page.get_by_role("dialog")
            dlg.get_by_label("Remind me at *").fill(iso_local(datetime.now() + timedelta(days=5))); dlg.get_by_role("button", name="Save changes").click()
            expect(page.get_by_text("Reminder updated")).to_be_visible()
            page.get_by_test_id("reminder-row").filter(has_text="Prepare questions").get_by_role("button", name="Delete").click(); page.get_by_test_id("confirm-ok").click()
            expect(page.get_by_text("Reminder deleted")).to_be_visible(); expect(page.get_by_test_id("reminder-row")).to_have_count(1)

        @check("15 notifications: view, mark one read (badge clears), mark all, delete")
        def _():
            page.get_by_role("link", name="Notifications").click(); rows = page.get_by_test_id("notification-row"); expect(rows).to_have_count(1)
            expect(rows.first.get_by_text("Send thank-you email")).to_be_visible(); expect(rows.first.get_by_text("New", exact=True)).to_be_visible()
            rows.first.get_by_role("button", name="Mark as read").click(); expect(page.get_by_test_id("unread-badge")).to_have_count(0)
            page.get_by_label("Filter notifications").select_option("1"); expect(page.get_by_text("No unread notifications")).to_be_visible()
            page.get_by_label("Filter notifications").select_option(""); page.get_by_test_id("mark-all-read").click(); expect(page.get_by_text("All notifications marked as read")).to_be_visible()
            page.get_by_test_id("notification-row").first.get_by_role("button", name="Delete").click(); page.get_by_test_id("confirm-ok").click()
            expect(page.get_by_text("Notification deleted")).to_be_visible(); expect(page.get_by_text("No notifications yet")).to_be_visible()

        @check("16 dashboard reflects the data (counts, status chart, upcoming interviews, recent activity)")
        def _():
            page.get_by_role("link", name="Dashboard").click()
            expect(page.get_by_test_id("stat-total-applications")).to_have_text("1"); expect(page.get_by_test_id("stat-upcoming-interviews")).to_have_text("1")
            expect(page.get_by_test_id("stat-pending-reminders")).to_have_text("0")
            expect(page.get_by_role("img", name="Applications by status")).to_be_visible(); assert page.get_by_role("img", name="Applications by status").bounding_box()["width"] <= 200; expect(page.get_by_text("Recent activity")).to_be_visible()
            expect(page.get_by_role("link", name="Acme Corporation – Backend Engineer")).to_be_visible(); expect(page.get_by_text("Top sources")).to_be_visible()

        @check("17 search, filter, sort and pagination over 40 applications")
        def _():
            token = page.evaluate("sessionStorage.getItem('jt.token')")
            for i in range(40):
                s, _b = call("POST", "/api/v1/applications", {"company_name": f"Bulk {i:02d} Inc", "job_title": "Engineer" if i % 2 else "Designer", "status": "applied" if i % 4 else "rejected"}, token); assert s == 201
            page.get_by_role("link", name="Applications").click(); expect(page.get_by_test_id("application-row")).to_have_count(15)
            expect(page.get_by_text("Page 1 of 3 · 41 results")).to_be_visible()
            page.get_by_role("button", name="Next ›").click(); expect(page.get_by_text("Page 2 of 3")).to_be_visible(); assert "page=2" in page.url
            page.get_by_role("button", name="Next ›").click(); expect(page.get_by_test_id("application-row")).to_have_count(11)
            page.get_by_label("Filter by status").select_option("rejected"); expect(page.get_by_test_id("application-row")).to_have_count(10)
            page.get_by_label("Filter by status").select_option(""); page.get_by_label("Search applications").fill("bulk 07")
            expect(page.get_by_test_id("application-row")).to_have_count(1); assert page.evaluate("document.activeElement.id") == "search-applications"
            page.get_by_label("Search applications").fill("zzz-nothing"); expect(page.get_by_text("No applications match your filters")).to_be_visible()
            page.get_by_role("button", name="Clear filters").click(); expect(page.get_by_test_id("application-row")).to_have_count(15)
            page.get_by_label("Sort by").select_option("company_name"); page.get_by_role("button", name="Sort order").click()
            expect(page.get_by_test_id("application-row").first.get_by_role("link")).to_have_text("Acme Corporation")

        @check("18 deleting an application asks for confirmation and removes its interviews and reminders")
        def _():
            page.get_by_label("Search applications").fill("acme"); expect(page.get_by_test_id("application-row")).to_have_count(1)
            page.get_by_role("button", name="Delete Acme Corporation").click(); page.get_by_role("button", name="Cancel").click()
            expect(page.get_by_test_id("application-row")).to_have_count(1)
            page.get_by_role("button", name="Delete Acme Corporation").click(); page.get_by_test_id("confirm-ok").click()
            expect(page.get_by_text("Application deleted")).to_be_visible()
            page.get_by_role("link", name="Interviews").click(); expect(page.get_by_text("No interviews found")).to_be_visible()
            page.get_by_role("link", name="Reminders").click(); expect(page.get_by_text("No reminders")).to_be_visible()

        @check("19 user-supplied text is rendered inertly (no XSS) and dangerous links are never clickable")
        def _():
            token = page.evaluate("sessionStorage.getItem('jt.token')")
            payload = '<img src=x onerror="window.__xss=1"><script>window.__xss=2</script>'
            s, app = call("POST", "/api/v1/applications", {"company_name": payload, "job_title": "<b>bold</b>", "notes": payload, "source": payload}, token); assert s == 201
            page.get_by_role("link", name="Applications").click(); expect(page.get_by_text(payload).first).to_be_visible()
            page.goto(f"{UI}/#/applications/{app['id']}"); expect(page.get_by_text(payload).first).to_be_visible(); page.wait_for_timeout(300)
            assert page.evaluate("window.__xss") is None; assert page.locator("img[src='x']").count() == 0 and page.locator("main b").count() == 0
            if not REAL:
                S2 = None
                from importlib import util
            call("DELETE", f"/api/v1/applications/{app['id']}", None, token)

        @check("20 keyboard and accessibility basics: skip link, landmarks, dialog focus/Escape, aria-current")
        def _():
            page.goto(UI + "/#/applications"); expect(page.get_by_role("link", name="Applications")).to_have_attribute("aria-current", "page")
            assert page.locator("header nav[aria-label='Main']").count() == 1 and page.locator("main#main").count() == 1 and page.locator("html[lang=en]").count() == 1
            page.get_by_test_id("new-application").focus(); page.keyboard.press("Enter"); dlg = page.get_by_role("dialog"); expect(dlg).to_be_visible()
            assert page.evaluate("document.activeElement.closest('dialog') !== null")
            page.keyboard.press("Escape"); expect(dlg).to_have_count(0)
            assert page.evaluate("[...document.querySelectorAll('input,select,textarea')].every(e => e.labels?.length || e.getAttribute('aria-label'))")

        @check("21 mobile layout (375px): no horizontal overflow, table collapses into cards, navigation usable")
        def _():
            mctx = browser.new_context(viewport={"width": 375, "height": 740}); m = mctx.new_page(); m.set_default_timeout(8000)
            m.goto(UI + "/#/login"); m.get_by_label("Email").fill(email); m.get_by_label("Password").fill(pw); m.get_by_role("button", name="Sign in").click()
            expect(m.get_by_role("heading", name="Dashboard")).to_be_visible()
            for route, h1 in (("/", "Dashboard"), ("/applications", "Applications"), ("/interviews", "Interviews"), ("/reminders", "Reminders"), ("/notifications", "Notifications")):
                m.goto(f"{UI}/#{route}"); expect(m.get_by_role("heading", name=h1, exact=True)).to_be_visible(); m.wait_for_timeout(250)
                assert m.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"horizontal overflow on {route}"
            m.goto(UI + "/#/applications"); expect(m.get_by_test_id("application-row").first).to_be_visible()
            assert m.evaluate("getComputedStyle(document.querySelector('.table.responsive td')).display") == "flex"
            m.screenshot(path=str(HERE / "mobile-applications.png")); mctx.close()

        @check("22 429 from the API is explained with the retry time (login)")
        def _():
            if REAL: return
            c = browser.new_context(); pg = c.new_page(); pg.goto(UI + "/#/login")
            pg.get_by_label("Email").fill("ratelimited@example.com"); pg.get_by_label("Password").fill("Whatever123"); pg.get_by_role("button", name="Sign in").click()
            expect(pg.get_by_text("Too many requests. Try again in 42 s.")).to_be_visible(); c.close()

        @check("23 server unreachable -> friendly error state with retry (no stack trace, no blank page)")
        def _():
            page.goto(UI + "/#/applications"); expect(page.get_by_test_id("new-application")).to_be_visible()
            page.route("**/api/v1/applications?**", lambda r: r.abort())
            page.get_by_label("Sort by").select_option("job_title")
            expect(page.get_by_text("Cannot reach the server")).to_be_visible(); expect(page.get_by_role("button", name="Try again")).to_be_visible()
            page.unroute("**/api/v1/applications?**"); page.get_by_role("button", name="Try again").click(); expect(page.get_by_test_id("application-row").first).to_be_visible()

        @check("24 session expiry (tokens invalidated server-side) -> redirect to login with notice, protected data hidden")
        def _():
            if REAL: return
            call("POST", "/__test__/expire-tokens"); page.reload()
            expect(page.get_by_role("heading", name="Sign in")).to_be_visible(); expect(page.get_by_text("Your session has expired")).to_be_visible()
            assert page.evaluate("sessionStorage.getItem('jt.token')") is None
            page.goto(UI + "/#/interviews"); expect(page.get_by_role("heading", name="Sign in")).to_be_visible()

        @check("25 no JavaScript errors and no 5xx responses during the whole run")
        def _():
            # The browser logs every failed HTTP request as a console error; the 401/409/aborted requests above
            # are provoked on purpose by tests 02-24, so only genuine JS errors and 5xx responses count.
            js_errors = [e for e in console_errors if "Failed to load resource" not in e]
            assert not js_errors, js_errors
            assert not bad_responses, bad_responses
            expected = {401, 409}
            unexpected = [e for e in console_errors if "Failed to load resource" in e and not any(f"status of {c}" in e or "ERR_FAILED" in e for c in expected)]
            assert not unexpected, unexpected

        browser.close()
    for pr in procs: pr.terminate()
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results)-len(failed)} passed, {len(failed)} failed"); sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
