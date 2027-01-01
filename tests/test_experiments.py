"""The follow lines and the 14-day tests: one change at a time, valid posts, honest results."""
import copy
from datetime import date, datetime, timedelta, timezone

import pytest

from alm import experiments as ex, library, prompt_engine
from alm.validator import validate, validate_affiliate

FIRST, LAST = date(2027, 1, 9), date(2027, 3, 20)


@pytest.fixture(autouse=True)
def clean_state(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "USED", tmp_path / "library_used.json")
    monkeypatch.setattr(prompt_engine, "HOOK_HISTORY", tmp_path / "hook_history.json")
    monkeypatch.setattr(ex, "RESULTS", tmp_path / "experiments.json")


def entry(eid):
    return next(e for e in library.entries() if e["id"] == eid)


def plain(monkeypatch, e, day):
    with monkeypatch.context() as m:
        m.setattr(ex, "shape", lambda p, e, d: p)
        return library.expand(e, day)


def test_whole_period_builds_from_the_library_with_balanced_versions(monkeypatch):
    def no_llm(*a, **k):
        raise AssertionError("LLM called")
    monkeypatch.setattr(prompt_engine, "chat_json", no_llm)
    import alm.affiliate_matcher as am
    monkeypatch.setattr(am, "_save_history", lambda *a: None)
    counts, seen, day = {}, set(), FIRST
    while day <= LAST:
        for fmt in "ABC":
            p, log = prompt_engine.generate(fmt, day)
            assert p["_library_id"] not in seen, log
            seen.add(p["_library_id"])
            assert validate_affiliate(p).ok and len(p["affiliate"]["pinned_comment"]) <= 800
            follow = "Follow Act Like Money" in p["caption"]["body"]
            test = p.get("_experiment") or {}
            if ex.SENSITIVE.search(" ".join(entry(p["_library_id"])["fields"])):
                assert not follow
            elif fmt != "A":
                assert follow and "Bonus tip" in p["affiliate"]["pinned_comment"]
            else:
                expected = test == {"id": "card_follow", "version": "B"} or day > date(2027, 2, 7)
                assert follow == expected == ("Bonus tip" in p["affiliate"]["pinned_comment"]) == bool(p.get("_follow"))
            if test:
                key = (test["id"], test["version"], fmt)
                counts[key] = counts.get(key, 0) + 1
        day += timedelta(days=1)
    print(counts)
    for t in ex.config()["tests"]:
        for fmt in t["formats"]:
            a, b = counts[(t["id"], "A", fmt)], counts[(t["id"], "B", fmt)]
            assert min(a, b) >= 5 and abs(a - b) <= 1, (t["id"], fmt, a, b)


def test_every_special_wording_is_a_valid_post():
    for eid in {**ex.extras()["H"], **ex.extras()["X"]}:
        e = entry(eid)
        assert not e["seasonal"]
        t = ex.by_id("reel_opening" if eid in ex.extras()["H"] else "reel_length")
        day = date.fromisoformat(t["start"]) + timedelta(days=1)  # a version B day
        p = library.expand(e, day)
        assert p["_experiment"]["version"] == "B"
        _, rep = validate(copy.deepcopy(p))
        assert rep.ok, (eid, rep.errors)


def test_opening_amounts_come_from_the_reel_itself():
    for eid, text in ex.extras()["H"].items():
        e = entry(eid)
        script = " ".join(e["fields"])
        assert not ex.AMOUNT.search(e["fields"][0])
        for amount in library._money(text):
            assert amount in library._money(script) or eid in {"a893837b", "3b6417f1"}, (eid, amount)


def test_each_version_b_changes_only_its_own_part(monkeypatch):
    def differs(eid, day):
        e = entry(eid)
        b, a = library.expand(e, day), library.expand(e, day - timedelta(days=1))
        return b, a
    card = next(e for e in library.entries() if ex._budget_card(e))
    b, a = library.expand(card, date(2027, 1, 12)), library.expand(card, date(2027, 1, 11))
    assert b["creative"].pop("headline") != a["creative"].pop("headline")
    assert b["creative"] == a["creative"] and b["caption"] == a["caption"] and b["hook"] == a["hook"]
    b, a = differs(next(iter(ex.extras()["H"])), date(2027, 2, 9))
    assert b["hook"].pop("text_overlay") != a["hook"].pop("text_overlay")
    assert b["creative"] == a["creative"] and b["caption"] == a["caption"] and b["hook"] == a["hook"]


def test_follow_line_sits_after_the_last_point_and_before_the_payday_line():
    for fmt in "BC":
        e = next(e for e in library.entries() if e["format"] == fmt and not e["seasonal"])
        segs = library.expand(e, date(2027, 1, 9))["creative"]["segments"]
        at = next(i for i, s in enumerate(segs) if s["voiceover"].startswith("Follow Act Like Money"))
        assert at == (len(segs) - 1 if fmt == "B" else len(segs) - 2)


def test_results_need_enough_viewers_and_a_clear_lead():
    t = ex.by_id("card_headline")

    def posts(a, b):
        rows = {f"a{i}": {"test": t["id"], "version": "A", "viewers": a} for i in range(7)}
        rows.update({f"b{i}": {"test": t["id"], "version": "B", "viewers": b} for i in range(7)})
        return {"posts": rows, "follows": {}}
    assert ex.summarise(t, posts(3, 11))["winner"] is None
    assert ex.summarise(t, posts(200, 210))["winner"] is None
    assert ex.summarise(t, posts(200, 300))["winner"] == "B"
    for test in ex.config()["tests"]:
        title, body = ex.issue_text(test, ex.summarise(test, {"posts": {}, "follows": {}}))
        assert test["name"] in title and "No clear winner" in body


def test_follow_results_use_the_right_days():
    t = ex.by_id("card_follow")
    saved = {"posts": {"x": {"test": t["id"], "version": "A", "viewers": 1000}, "y": {"test": t["id"], "version": "B", "viewers": 1000}},
             "follows": {"2027-01-24": 99, "2027-01-25": 1, "2027-01-26": 4, "2027-01-28": 2}}
    s = ex.summarise(t, saved)
    assert (s["A"]["value"], s["B"]["value"], s["winner"]) == (1, 6, "B")


def test_finished_test_is_reported_once(monkeypatch):
    from alm import meta_graph, token_health
    sent = []
    monkeypatch.setattr(meta_graph, "has_page_token", lambda: True)
    monkeypatch.setattr(ex, "_tested_posts", lambda: [])
    monkeypatch.setattr(token_health, "_gh", lambda *a, **k: sent.append(k["json"]["title"]) or {"number": 1})
    ex.report(datetime(2027, 1, 27, tzinfo=timezone.utc))
    assert sent == []
    for d in (28, 29):
        monkeypatch.setattr(meta_graph, "daily_follows", lambda a, b: {})
        ex.report(datetime(2027, 1, d, tzinfo=timezone.utc))
    assert sent == ["Test result: Card headline"]
