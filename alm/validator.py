"""Compliance + quality validation gate (spec section 5, A-D).

Every payload passes through `validate()` before anything is rendered or
queued. Hard failures (errors) block publishing and are fed back to the LLM
for a rewrite; warnings go to the daily Human Quality Gate.

Usage:
    python -m alm.validator examples/sample_format_c.json
"""
from __future__ import annotations

import difflib
import json
import re
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

from . import SCHEMA_PATH, load_json, settings

# ---------------------------------------------------------------- rule lists
URL_RE = re.compile(
    r"(https?://|www\.|\b[a-z0-9-]+\.(com|net|org|co|io|ly|me|app|link|shop|store|uk|au|ca)\b(/|\s|$)|selar|bit\.ly|link in bio)",
    re.I,
)

ENGAGEMENT_BAIT = [
    r"\bcomment\s+(yes|no|amen|me|done|\d+|\"[^\"]+\"|'[^']+')\s+(if|below|to)\b",
    r"\btype\s+['\"]?\w+['\"]?\s+(if|below|to|in the comments)\b",
    r"\b(like|react)\s+(this\s+)?(if|for)\b",
    r"\bshare\s+(this\s+)?(in|within)\s+\d+\s*(sec|seconds|minutes)\b",
    r"\bshare\s+(this\s+)?if\b",
    r"\bshare\s+(this\s+)?(with|to)\s+(everyone|all your friends)\b",
    r"\btag\s+(a|someone|somebody|your|\d+)\b",
    r"\b(1|one)\s+like\s*=",
    r"\bvote\s+(by|with)\s+(reacting|reactions|likes)\b",
    r"\bdon'?t\s+scroll\b",
    r"\bif you don'?t share\b",
    r"\bfollow\s+(for|to)\s+(part|more)\b.*\bor\b",
    r"\bsay\s+['\"]?\w+['\"]?\s+in the comments\b",
    r"\bdrop\s+an?\s+['\"]?\S+['\"]?\s+(if|below)\b",
    r"\bonly\s+\d+%\s+(of people\s+)?(can|will)\b",
]

GET_RICH = [
    r"\bget rich\b",
    r"(?<!no )(?<!not )(?<!never )(?<!nothing is )(?<!isn't )(?<!aren't )\bguarantee(d|s)?\b",
    r"\brisk[- ]free\b", r"\bdouble your money\b",
    r"\b(rich|money|wealth|results?)\s+overnight\b", r"\bovernight\s+(success|riches|income|millionaire)\b", r"\bquit your job\b", r"\bpassive income\b.*\b(easy|instant|fast)\b",
    r"\b(easy|instant|fast)\b.*\bpassive income\b", r"\bsecret (they|banks)\b",
    r"\bfinancial freedom in \d+\s*(days|weeks)\b", r"\bmillionaire\b.*\b(in|by)\b.*\b\d+\b",
    r"\b\d{2,}% (returns?|roi)\b", r"\bcan'?t lose\b", r"\bfree money\b",
]

IMPERSONATION = [
    r"\bas an? (licensed|certified|registered)\s+(financial|investment|tax)\b",
    r"\bi'?m an? (licensed|certified|registered)?\s*(cpa|cfp|financial advisor|financial adviser|accountant|tax advisor)\b",
    r"\b(irs|hmrc|ato|cra) (official|agent|says you must)\b",
    r"\bgovernment (official|approved)\b",
]

EDU_FRAMING = re.compile(r"\b(educational|education|not financial advice|example|illustrative|your numbers will differ|general information)\b", re.I)
CALLOUT_RE = re.compile(r"\bfirst comment\b", re.I)
PAYDAY_RE = re.compile(r"\bsave (this|it)\b.*\bpayday\b|\bpayday\b.*\bsave (this|it)\b", re.I)
VERB_START = re.compile(r"^[A-Z][a-z]+")


class Report:
    def __init__(self):
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.checks: list[dict] = []

    def check(self, name: str, ok: bool, msg: str, hard: bool = True):
        self.checks.append({"check": name, "pass": bool(ok), "hard": hard})
        if not ok:
            (self.errors if hard else self.warnings).append(f"[{name}] {msg}")

    @property
    def ok(self) -> bool:
        return not self.errors


def _texts_public(p: dict) -> dict[str, str]:
    """All text that appears in the post itself (NOT the pinned comment)."""
    out = {
        "caption.body": p["caption"]["body"],
        "caption.discussion_prompt": p["caption"]["discussion_prompt"],
        "caption.first_comment_callout": p["caption"]["first_comment_callout"],
        "hook.text_overlay": p["hook"]["text_overlay"],
        "hook.open_loop_first_3s": p["hook"]["open_loop_first_3s"],
        "hashtags": " ".join(p["hashtags"]),
    }
    c = p["creative"]
    if c["kind"] == "breakdown_card":
        out.update({"card.headline": c["headline"], "card.subheadline": c["subheadline"],
                    "card.actionable_step": c["actionable_step"]})
        out["card.lines"] = " ".join(li["label"] for li in p["solution"]["realistic_math"]["line_items"])
    else:
        out["segments.on_screen"] = " ".join(s["on_screen_text"] for s in c["segments"])
        out["segments.voiceover"] = " ".join(s["voiceover"] for s in c["segments"])
        out["end_payoff"] = c["end_payoff"]
        if c["kind"] == "countdown_reel":
            out["header_pill"] = c["header_pill"]
            out["countdown"] = " ".join(i["trap_or_myth"] + " " + i["realistic_fix"] for i in c["countdown"])
    if p.get("voiceover"):
        out["voiceover.script_full"] = p["voiceover"]["script_full"]
    return out


def _any(patterns, text):
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            return m.group(0)
    return None


def validate(payload: dict, recent_hooks: list[str] | None = None, cfg: dict | None = None) -> tuple[dict, Report]:
    cfg = cfg or settings()
    comp_cfg = cfg["compliance"]
    r = Report()

    # ---- 0. JSON schema
    schema = load_json(SCHEMA_PATH)
    public = {k: v for k, v in payload.items() if not k.startswith("_")}  # "_" keys are internal notes
    errs = sorted(Draft202012Validator(schema).iter_errors(public), key=lambda e: list(e.path))
    for e in errs[:15]:
        r.check("schema", False, f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message[:200]}")
    if errs:
        return payload, r  # can't safely run the rest
    r.check("schema", True, "")

    tier12 = {"US", "CA", "UK", "IE", "EU", "AU", "NZ", "SG", "AE"}
    regions = set(payload["pain_point"].get("region_focus") or [])
    r.check("tier1_2_markets", bool(regions) and regions <= tier12,
            f"region_focus must be Tier-1/2 only, got {sorted(regions)}")

    fmt, c = payload["format"], payload["creative"]
    kinds = {"A": "breakdown_card", "B": "lifestyle_broll_reel", "C": "countdown_reel"}
    r.check("format_kind", c["kind"] == kinds[fmt], f"format {fmt} needs creative.kind={kinds[fmt]}")

    texts = _texts_public(payload)
    all_public = "\n".join(texts.values())

    # ---- 1. Permanent rule: pain -> realistic solution
    sol = payload["solution"]
    r.check("pain_specific", len(re.findall(r"\d", payload["pain_point"]["real_world_scenario"] + payload["pain_point"]["statement"])) > 0
            or any(w in payload["pain_point"]["real_world_scenario"].lower() for w in
                   ["payday", "rent", "bill", "checkout", "grocer", "overdraft", "repair", "school", "mortgage", "card"]),
            "pain point must name a concrete everyday moment or number")
    bad_steps = [s["action"] for s in sol["steps"] if not VERB_START.match(s["action"])]
    r.check("actionable_steps", not bad_steps, f"steps must start with a verb: {bad_steps}")
    math = sol["realistic_math"]
    r.check("math_present", len(math["line_items"]) >= 2, "need itemised math")
    if fmt == "A":
        # numbers must reconcile: first positive item is income, the rest are outflows -> result
        amts = [li["amount"] for li in math["line_items"]]
        income_style = amts[0] > 0 and all(a <= 0 for a in amts[1:])
        if income_style:
            calc = round(sum(amts), 2)
        else:
            calc = round(sum(abs(a) for a in amts), 2)
        r.check("math_reconciles", abs(calc - math["result_amount"]) <= max(1, 0.01 * abs(math["result_amount"])),
                f"line items sum to {calc} but result_amount is {math['result_amount']} "
                "(use income as first positive item and expenses as negatives, or list parts that sum to the result)")
    r.check("educational_framing", bool(EDU_FRAMING.search(sol["educational_disclaimer"])),
            "educational_disclaimer must say it is educational / illustrative / not financial advice")

    # ---- 5C. No links in the post, no engagement bait, no clickbait
    for field, t in texts.items():
        m = URL_RE.search(t)
        r.check("no_links_in_post", not m, f"{field} contains a link/domain ('{m.group(0) if m else ''}'). Links go in the pinned comment only")
        bait = _any(ENGAGEMENT_BAIT, t)
        r.check("no_engagement_bait", not bait, f"{field} has engagement bait: '{bait}'")
    r.check("first_comment_callout", bool(CALLOUT_RE.search(payload["caption"]["first_comment_callout"]))
            and payload["caption"]["first_comment_callout"].strip()[:30] in payload["caption"]["body"],
            "caption.body must include the first_comment_callout sentence mentioning the 'first comment'")
    dp = payload["caption"]["discussion_prompt"].strip()
    r.check("discussion_prompt_question", dp.endswith("?") and len(dp.split()) >= 5,
            "discussion_prompt must be a genuine open question ending with '?'")

    # ---- 5D. Misinformation / promises / impersonation
    gr = _any(GET_RICH, all_public)
    r.check("no_get_rich_claims", not gr, f"unrealistic promise found: '{gr}'")
    imp = _any(IMPERSONATION, all_public)
    r.check("no_impersonation", not imp, f"impersonation/authority claim found: '{imp}'")

    # ---- 5B. Originality / anti-AI-slop
    me = payload["compliance"]["meaningful_enhancement"]
    generic = [k for k, v in me.items() if v.strip().lower() in {"yes", "true", "n/a", "original", "custom"}]
    r.check("meaningful_enhancement", not generic, f"meaningful_enhancement fields too generic: {generic}")
    hook = payload["hook"]["text_overlay"]
    # ---- First-3-seconds hook quality (owner priority, 25 Dec 2026)
    slow = re.compile(r"^\s*(hey|hi|hello|welcome|so[, ]|today (i|we)|in this (video|post)|let me|i want to|"
                      r"have you ever wondered|here'?s a (quick )?tip)\b", re.I)
    r.check("hook_fast_open", not slow.search(hook), f"hook opens slowly ('{hook[:40]}'): lead with the money moment")
    r.check("hook_short", len(hook.split()) <= 12, f"hook is {len(hook.split())} words; keep it to 12 or fewer",
            hard=False)
    r.check("hook_concrete", bool(re.search(r"\d|\byou(r)?\b", hook, re.I)),
            "hook should carry a number or speak to 'you'", hard=False)
    recent_hooks = recent_hooks or []
    if recent_hooks:
        sim = max(difflib.SequenceMatcher(None, hook.lower(), h.lower()).ratio() for h in recent_hooks)
        r.check("hook_not_repeated", sim < comp_cfg["max_hook_similarity"],
                f"hook is {sim:.0%} similar to a hook used in the last {comp_cfg['history_days_for_similarity']} days")

    # ---- Format-specific retention rules
    if fmt in ("B", "C"):
        r.check("voiceover_present", "voiceover" in payload and "broll" in payload, "Reels need voiceover + broll")
        segs = c["segments"]
        gaps = [round(b["t_start"] - a["t_end"], 2) for a, b in zip(segs, segs[1:])]
        r.check("zero_dead_air", segs[0]["t_start"] == 0 and all(abs(g) <= comp_cfg["max_segment_gap_s"] for g in gaps),
                f"segments must start at 0 and be contiguous (gaps: {gaps})")
        r.check("pattern_interrupt_2_5s", segs[0]["t_end"] <= comp_cfg["pattern_interrupt_max_s"] + 0.01,
                f"first (hook) segment must end by {comp_cfg['pattern_interrupt_max_s']}s, ends at {segs[0]['t_end']}")
        r.check("duration_matches", abs(segs[-1]["t_end"] - c["target_duration_s"]) <= 1.0,
                "target_duration_s must equal the last segment's t_end")
        for i, s in enumerate(segs):
            dur = s["t_end"] - s["t_start"]
            wps = len(s["voiceover"].split()) / dur if dur > 0 else 99
            if i == 0:
                continue  # hook beat is often a short punchy phrase
            r.check("pace_words_per_second",
                    comp_cfg["reel_words_per_second_min"] - 0.6 <= wps <= comp_cfg["reel_words_per_second_max"] + 0.4,
                    f"segment {i} pace {wps:.1f} words/s is outside natural range", hard=False)
        if "voiceover" in payload:
            joined = " ".join(s["voiceover"].strip() for s in segs)
            r.check("script_matches_segments",
                    difflib.SequenceMatcher(None, joined, payload["voiceover"]["script_full"].strip()).ratio() > 0.95,
                    "voiceover.script_full must equal the segment voiceovers joined in order")
        if fmt == "C":
            ns = [i["n"] for i in c["countdown"]]
            r.check("countdown_descending", ns == sorted(ns, reverse=True) and ns[-1] == 1,
                    f"countdown must count down to 1, got {ns}")
            r.check("save_for_payday_payoff", bool(PAYDAY_RE.search(c["end_payoff"])),
                    "end_payoff must include a 'save this for payday' payoff")
        if payload["compliance"]["visual_type"] == "typography_only":
            r.check("reel_visual_type", False, "Reels must declare real_stock_broll or ai_generated_* visuals")
    else:
        r.check("card_typography_only", payload["compliance"]["visual_type"] == "typography_only",
                "Format A must be typography_only")

    # ---- 5A. AI label decision
    vt, vo = payload["compliance"]["visual_type"], payload["compliance"]["voice_type"]
    reasons = []
    if vt == "ai_generated_photoreal":
        reasons.append("photorealistic AI visuals")
    if vo == "synthetic_cloned_or_impersonating":
        r.check("no_voice_impersonation", False, "cloned/impersonating voices are banned")
    if vo == "synthetic_neutral_narration" and comp_cfg["label_synthetic_narration"]:
        reasons.append("realistic-sounding synthetic voiceover (conservative setting)")
    label = bool(reasons)
    payload["compliance"]["ai_label_required"] = label
    payload["compliance"]["ai_label_reason"] = (
        "; ".join(reasons) if label else
        "Exempt: typography-only card / real stock B-roll with AI-assisted scriptwriting, no faked person")
    payload["compliance"]["publish_mode"] = "draft_for_ai_label" if label else "queue"
    payload["compliance"]["checks"] = r.checks
    return payload, r


def validate_affiliate(payload: dict) -> Report:
    """Checks on the pinned comment (the ONLY place a link may live)."""
    r = Report()
    aff = payload.get("affiliate")
    r.check("affiliate_present", bool(aff), "no affiliate match staged")
    if aff:
        pc = aff["pinned_comment"]
        r.check("comment_has_link", aff["url"] in pc, "pinned comment must contain the matched URL")
        r.check("comment_disclosure", bool(re.search(r"affiliate", pc, re.I)), "pinned comment needs an affiliate disclosure")
        gr = _any(GET_RICH, pc)
        r.check("comment_no_promises", not gr, f"pinned comment makes a promise: '{gr}'")
        bait = _any(ENGAGEMENT_BAIT, pc)
        r.check("comment_no_bait", not bait, f"pinned comment has engagement bait: '{bait}'")
    return r


if __name__ == "__main__":
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out, rep = validate(data)
    print(json.dumps({"ok": rep.ok, "errors": rep.errors, "warnings": rep.warnings,
                      "ai_label_required": out["compliance"].get("ai_label_required"),
                      "publish_mode": out["compliance"].get("publish_mode")}, indent=2))
    sys.exit(0 if rep.ok else 1)
