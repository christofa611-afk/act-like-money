"""Every post goes live at a sensible hour in its own country, and posts never bunch up."""
from datetime import date, datetime, timedelta

from alm import library, settings
from alm.buffer_client import due_at

REGIONS = [r for r in settings()["region_times"] if not r.startswith("_")]
YEAR = [date(2026, 12, 27) + timedelta(days=n) for n in range(370)]


def due(fmt, region, day):
    return datetime.fromisoformat(due_at({"format": fmt, "publish_date": day.isoformat(), "pain_point": {"region_focus": [region]}}))


def test_every_library_region_has_its_own_times():
    assert {e["region"] for e in library.entries()} <= set(REGIONS)


def test_local_hours_are_sensible():
    for e in library.entries():
        t = due(e["format"], e["region"], date.fromisoformat(e["date"]))
        assert t.date().isoformat() == e["date"] and 7 <= t.hour < 22


def test_posts_never_bunch_up_for_any_mix_of_countries():
    for day in YEAR:
        spans = []
        for d in (day, day + timedelta(days=1)):
            for fmt in "ABC":
                times = [due(fmt, r, d).timestamp() for r in REGIONS]
                spans.append([(t, (d, fmt)) for t in times])
        posts = [p for s in spans for p in s]
        for t1, k1 in posts:
            for t2, k2 in posts:
                assert k1 == k2 or abs(t1 - t2) >= 90 * 60, (k1, k2)


def test_tomorrows_posts_are_still_ahead_when_the_backup_run_builds_them():
    for day in YEAR:
        run = datetime.fromisoformat(f"{day - timedelta(days=1)}T09:05:00+00:00")
        assert all(due(f, r, day) - run > timedelta(hours=2) for f in "ABC" for r in REGIONS)


def test_unknown_region_uses_the_default_slot():
    assert due("A", "??", YEAR[0]).hour == 7
