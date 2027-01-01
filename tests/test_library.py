"""The pre-written year of posts: every entry must pass the same gate as a live post."""
from datetime import date, timedelta

import pytest

from alm import library, prompt_engine


@pytest.fixture(autouse=True)
def clean_state(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "USED", tmp_path / "library_used.json")
    monkeypatch.setattr(prompt_engine, "remember_hook", lambda p: None)
    # The live hook history grows with every run, so real posts would count as repeats of themselves here.
    monkeypatch.setattr(prompt_engine, "HOOK_HISTORY", tmp_path / "hook_history.json")


def test_whole_library_is_valid():
    assert library.check() == []


def test_every_day_has_one_post_per_format():
    days = {}
    for e in library.entries():
        days.setdefault(e["date"], []).append(e["format"])
    first, last = date.fromisoformat(min(days)), date.fromisoformat(max(days))
    for n in range((last - first).days + 1):
        assert sorted(days[(first + timedelta(days=n)).isoformat()]) == ["A", "B", "C"]


def test_generate_uses_library_without_llm_and_never_repeats(monkeypatch):
    def no_llm(*a, **k):
        raise AssertionError("LLM called while the library still had posts")
    monkeypatch.setattr(prompt_engine, "chat_json", no_llm)
    seen, day = set(), date.fromisoformat(min(e["date"] for e in library.entries()))
    for n in range(10):
        for fmt in "ABC":
            p, log = prompt_engine.generate(fmt, day + timedelta(days=n))
            assert p["_library_id"] not in seen, log
            seen.add(p["_library_id"])
            assert p["affiliate"]["url"] not in p["caption"]["body"]


def test_same_day_rerun_gives_same_post():
    day = date(2027, 1, 12)
    first, _ = prompt_engine.generate("A", day)
    again, _ = prompt_engine.generate("A", day)
    assert first["_library_id"] == again["_library_id"]


def test_page_keeps_posting_after_library_ends(monkeypatch):
    def down(*a, **k):
        raise prompt_engine.LLMError("offline")
    monkeypatch.setattr(prompt_engine, "chat_json", down)
    first, _ = prompt_engine.generate("B", date(2027, 1, 12))
    monkeypatch.setattr(library, "pick", lambda *a, **k: None)
    p, log = prompt_engine.generate("B", date(2028, 2, 1))
    assert p["_library_id"] == first["_library_id"], log
