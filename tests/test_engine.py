"""Run: python -m pytest -q tests/"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alm import affiliate_matcher  # noqa: E402
from alm.validator import validate, validate_affiliate  # noqa: E402


def sample(fmt):
    return json.loads((ROOT / "examples" / f"sample_format_{fmt}.json").read_text())


def errors(p, hooks=None):
    _, rep = validate(copy.deepcopy(p), hooks)
    return " ".join(rep.errors)


def test_samples_pass():
    for f in "abc":
        _, rep = validate(sample(f))
        assert rep.ok, rep.errors


def test_link_in_caption_blocked():
    p = sample("a")
    p["caption"]["body"] += " Get it at https://selar.com/8c0n588438"
    assert "no_links_in_post" in errors(p)
    p = sample("b")
    p["caption"]["body"] += " Grab it on selar dot com"
    assert "no_links_in_post" in errors(p)


def test_engagement_bait_blocked():
    for bait in ["Comment YES if you agree", "Share this in 5 seconds", "Tag someone who needs this",
                 "Like if you're on one income", "Type 1 below if this is you", "Don't scroll past this"]:
        p = sample("c")
        p["caption"]["body"] += "\n" + bait
        assert "no_engagement_bait" in errors(p), bait


def test_genuine_prompt_allowed():
    p = sample("a")
    assert "no_engagement_bait" not in errors(p)


def test_get_rich_and_impersonation_blocked():
    p = sample("b")
    p["caption"]["body"] += " This is guaranteed to make you rich overnight."
    assert "no_get_rich_claims" in errors(p)
    p = sample("b")
    p["caption"]["body"] += " As a licensed financial advisor I recommend this."
    assert "no_impersonation" in errors(p)


def test_negated_guarantee_ok():
    p = sample("a")
    p["caption"]["body"] += " Results are not guaranteed."
    assert "no_get_rich_claims" not in errors(p)


def test_math_must_reconcile():
    p = sample("a")
    p["solution"]["realistic_math"]["result_amount"] = 999
    assert "math_reconciles" in errors(p)


def test_dead_air_and_hook_timing():
    p = sample("c")
    p["creative"]["segments"][3]["t_start"] += 1.0
    assert "zero_dead_air" in errors(p)
    p = sample("c")
    p["creative"]["segments"][0]["t_end"] = 4.0
    p["creative"]["segments"][1]["t_start"] = 4.0
    assert "pattern_interrupt_2_5s" in errors(p)


def test_countdown_payday_payoff():
    p = sample("c")
    p["creative"]["end_payoff"] = "That's the list, good luck out there."
    assert "save_for_payday_payoff" in errors(p)


def test_repeated_hook_blocked():
    p = sample("c")
    assert "hook_not_repeated" in errors(p, ["5 Money Traps Keeping Single-Income Families Broke in 2025"])


def test_ai_label_logic():
    a, _ = validate(sample("a"))
    assert a["compliance"]["ai_label_required"] is False and a["compliance"]["publish_mode"] == "queue"
    b, _ = validate(sample("b"))
    assert b["compliance"]["ai_label_required"] is True and b["compliance"]["publish_mode"] == "draft_for_ai_label"
    p = sample("b")
    p["compliance"]["visual_type"] = "ai_generated_photoreal"
    p["compliance"]["voice_type"] = "human_recorded"
    out, _ = validate(p)
    assert out["compliance"]["ai_label_required"] is True


def test_cloned_voice_banned():
    p = sample("b")
    p["compliance"]["voice_type"] = "synthetic_cloned_or_impersonating"
    assert "no_voice_impersonation" in errors(p)


def test_affiliate_matcher(tmp_path):
    affiliate_matcher._SESSION.clear()
    urls = {p["url"] for p in json.loads((ROOT / "config" / "affiliates.json").read_text())["products"]}
    assert len(urls) == 6
    picks = []
    for f in "abc":
        p = affiliate_matcher.apply(sample(f), commit=False)
        a = p["affiliate"]
        assert a["url"] in urls and a["url"] in a["pinned_comment"]
        assert a["url"] not in p["caption"]["body"]
        assert "first comment" in p["caption"]["body"].lower()
        assert validate_affiliate(p).ok
        picks.append(a["product_id"])
    assert picks[0] != picks[1]  # rotation
    s = sample("c")
    s["pain_point"]["category"] = "content_creator_income"
    s["publish_date"] = "2027-01-02"
    assert affiliate_matcher.apply(s, commit=False)["affiliate"]["match_type"] == "direct"
