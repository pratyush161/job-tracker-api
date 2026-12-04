import importlib.util
import pathlib
import sys
from collections import Counter
from datetime import datetime, timezone

_path = pathlib.Path(__file__).resolve().parents[2] / "app/db/seed_data.py"
_spec = importlib.util.spec_from_file_location("_seed_data", _path)
sd = importlib.util.module_from_spec(_spec)
sys.modules["_seed_data"] = sd  # dataclasses need the module registered
_spec.loader.exec_module(sd)

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
ORDER = ["wishlist", "applied", "screening", "interviewing", "offer", "accepted"]


def test_generates_at_least_requested_number_of_rows_for_all_sizes():
    for n in (1, 50, 1000, 5000, 10000):
        data = sd.generate(n, 1, NOW)
        assert data.total_records >= n
        assert data.total_records - n <= 40  # overshoot is bounded by one application bundle
        assert sum(data.counts().values()) == data.total_records


def test_deterministic_for_same_seed_and_different_for_other_seed():
    a, b, c = sd.generate(500, 7, NOW), sd.generate(500, 7, NOW), sd.generate(500, 8, NOW)
    assert a == b
    assert a != c


def test_all_major_entities_and_statuses_are_present_at_1000_rows():
    data = sd.generate(1000, 42, NOW)
    counts = data.counts()
    assert all(v > 0 for v in counts.values())
    assert {a.status for a in data.applications} >= {"applied", "screening", "interviewing", "rejected", "wishlist"}
    ivs = [i for a in data.applications for i in a.interviews]
    assert {"scheduled", "completed"} <= {i.status for i in ivs}
    rems = [r for a in data.applications for r in a.reminders]
    assert any(not r.notified for r in rems) and any(r.is_completed for r in rems)
    notes = [n for a in data.applications for n in a.notifications]
    assert any(n.is_read for n in notes) and any(not n.is_read for n in notes)


def test_every_application_belongs_to_a_real_user_and_users_are_unique():
    data = sd.generate(1000, 3, NOW)
    emails = [u.email for u in data.users]
    assert len(set(emails)) == len(emails) and all(e.endswith("@example.test") for e in emails)
    assert {a.user_index for a in data.applications} == set(range(len(data.users)))  # every user has data
    assert all(0 <= a.user_index < len(data.users) for a in data.applications)


def test_not_copies_of_one_record():
    data = sd.generate(1000, 5, NOW)
    assert len({(a.company_name, a.job_title, a.created_at) for a in data.applications}) > len(data.applications) * 0.9
    assert len({a.created_at for a in data.applications}) > 100


def test_history_is_a_valid_monotonic_funnel_ending_in_current_status():
    for a in sd.generate(2000, 11, NOW).applications:
        h = a.history
        assert h[0].old_status is None and h[-1].new_status == a.status
        assert [x.new_status for x in h[:-1]] == [y.old_status for y in h[1:]]
        times = [x.changed_at for x in h]
        assert times == sorted(times) and times[0] >= a.created_at and times[-1] <= NOW
        progress = [ORDER.index(x.new_status) for x in h if x.new_status in ORDER]
        assert progress == sorted(progress)
        assert (a.applied_date is not None) == any(x.new_status == "applied" for x in h)


def test_interviews_are_consistent_with_status_and_never_overlap_per_user():
    data = sd.generate(5000, 13, NOW)
    by_user = {}
    for a in data.applications:
        reached = {h.new_status for h in a.history}
        for iv in a.interviews:
            assert reached & {"screening", "interviewing", "offer"}  # no interviews before the employer responded
            if iv.status == "scheduled":
                assert iv.scheduled_at > NOW
            else:
                assert iv.scheduled_at < NOW
            assert 0 < iv.duration_minutes <= 1440
            by_user.setdefault(a.user_index, []).append(iv)
    for ivs in by_user.values():
        ivs.sort(key=lambda i: i.scheduled_at)
        for x, y in zip(ivs, ivs[1:]):
            from datetime import timedelta

            assert x.scheduled_at + timedelta(minutes=x.duration_minutes) <= y.scheduled_at


def test_reminder_and_notification_links_are_valid():
    for a in sd.generate(3000, 17, NOW).applications:
        for r in a.reminders:
            if r.interview_index is not None:
                assert 0 <= r.interview_index < len(a.interviews) and a.interviews[r.interview_index].status == "scheduled"
                assert r.remind_at > NOW and not r.notified
        interview_links = [r.interview_index for r in a.reminders if r.interview_index is not None]
        assert len(interview_links) == len(set(interview_links))  # one reminder per interview (unique constraint)
        for n in a.notifications:
            if n.reminder_index is not None:
                assert a.reminders[n.reminder_index].notified
        delivered = Counter(n.reminder_index for n in a.notifications if n.reminder_index is not None)
        assert all(v == 1 for v in delivered.values())  # exactly one notification per delivered reminder


def test_salary_and_currency_satisfy_db_check_constraints():
    for a in sd.generate(3000, 19, NOW).applications:
        assert len(a.currency) == 3
        if a.salary_min is not None:
            assert a.salary_min >= 0 and a.salary_max >= a.salary_min


def test_rejects_non_positive_count():
    try:
        sd.generate(0)
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_seed_email_prefix_matches_generated_emails():
    assert all(u.email.startswith(sd.seed_email_prefix(9)) for u in sd.generate(100, 9, NOW).users)
