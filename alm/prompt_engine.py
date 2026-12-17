"""Master Content & Pain-to-Solution Prompt Engine.

generate(fmt, day) ->
    1. pick today's pain category + region (rotation weighted by the analytics loop)
    2. fill the Format A/B/C prompt template (research brief, recent hooks, schema)
    3. call the free LLM chain and parse JSON
    4. run the compliance gate; on failure feed the exact errors back and retry
    5. run the affiliate matcher and stage the pinned comment
    6. on total failure, fall back to an evergreen payload from the fallback pool

CLI:
    python -m alm.prompt_engine --format A --date 2026-12-18 --out out/
    python -m alm.prompt_engine --format C --offline examples/sample_format_c.json --out out/
"""
from __future__ import annotations

import argparse
import copy
import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

from . import PROMPTS, ROOT, SCHEMA_PATH, STATE, load_json, settings
from .affiliate_matcher import apply as apply_affiliate
from .llm import LLMError, chat_json
from .validator import validate, validate_affiliate

TEMPLATES = {"A": "format_a_breakdown_card.md", "B": "format_b_lifestyle_reel.md", "C": "format_c_countdown_reel.md"}

PAIN_ROTATION = {
    "A": ["single_income_budget", "paycheck_to_paycheck", "starting_over_40plus", "debt_payoff",
          "emergency_savings", "low_income_budgeting", "housing_costs", "retirement_catchup_40plus",
          "single_parent_costs", "rising_living_costs", "income_gap_side_income"],
    "B": ["emergency_savings", "starting_over_40plus", "paycheck_to_paycheck", "retirement_catchup_40plus",
          "irregular_income", "income_gap_side_income", "credit_score_repair", "single_income_budget"],
    "C": ["debt_payoff", "single_income_budget", "rising_living_costs", "low_income_budgeting",
          "starting_over_40plus", "small_business_side_hustle", "paycheck_to_paycheck", "content_creator_income"],
}
REGIONS = [("US", "USD"), ("UK", "GBP"), ("US", "USD"), ("CA", "CAD"), ("AU", "AUD"), ("US", "USD"),
           ("EU", "EUR"), ("UK", "GBP"), ("SG", "SGD"), ("NZ", "NZD")]

HOOK_HISTORY = STATE / "hook_history.json"
OPTIMIZATION = STATE / "optimization.json"
FALLBACK_DIR = ROOT / "examples"


# ------------------------------------------------------------------ state
def _read(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def recent_hooks(days: int, today: date) -> list[str]:
    cutoff = (today - timedelta(days=days)).isoformat()
    return [h["hook"] for h in _read(HOOK_HISTORY, []) if h["date"] >= cutoff]


def remember_hook(payload: dict) -> None:
    hist = _read(HOOK_HISTORY, [])
    hist.append({"date": payload["publish_date"], "format": payload["format"],
                 "hook": payload["hook"]["text_overlay"], "category": payload["pain_point"]["category"]})
    HOOK_HISTORY.parent.mkdir(parents=True, exist_ok=True)
    HOOK_HISTORY.write_text(json.dumps(hist[-400:], indent=2), encoding="utf-8")


def pick_pain_and_region(fmt: str, day: date) -> tuple[str, str, str]:
    opt = _read(OPTIMIZATION, {})
    weights = opt.get("category_weights", {})
    cats = PAIN_ROTATION[fmt]
    rng = random.Random(f"{day.isoformat()}-{fmt}")
    w = [max(0.2, weights.get(c, 1.0)) for c in cats]
    # avoid repeating yesterday's category for this format
    used = {h["category"] for h in _read(HOOK_HISTORY, []) if h["format"] == fmt
            and h["date"] >= (day - timedelta(days=2)).isoformat()}
    choices = [(c, wt) for c, wt in zip(cats, w) if c not in used] or list(zip(cats, w))
    cat = rng.choices([c for c, _ in choices], weights=[wt for _, wt in choices])[0]
    region, cur = REGIONS[(day.toordinal() + "ABC".index(fmt)) % len(REGIONS)]
    return cat, region, cur


# ------------------------------------------------------------------ prompts
def build_prompts(fmt: str, day: date, research_brief: str, cfg: dict) -> tuple[str, str, dict]:
    cat, region, cur = pick_pain_and_region(fmt, day)
    opt = _read(OPTIMIZATION, {})
    hooks = recent_hooks(cfg["compliance"]["history_days_for_similarity"], day)
    slot = cfg["daily_slots"][fmt]["slot"]
    schema_text = json.dumps(load_json(SCHEMA_PATH), separators=(",", ":"))
    fill = {
        "date": day.isoformat(), "slot": slot, "region_focus": region, "currency": cur,
        "pain_category": cat, "research_brief": research_brief or "(no fresh research today: use evergreen pains for this category)",
        "optimization_notes": "\n".join(f"- {n}" for n in opt.get("notes", [])) or "- (no data yet)",
        "recent_hooks": "\n".join(f"- {h}" for h in hooks[-40:]) or "- (none yet)",
        "voices": ", ".join(cfg["voice"]["voices"]), "schema": schema_text,
    }
    user = (PROMPTS / TEMPLATES[fmt]).read_text(encoding="utf-8")
    for k, v in fill.items():
        user = user.replace("{{" + k + "}}", str(v))
    system = (PROMPTS / "system_master.md").read_text(encoding="utf-8")
    meta = {"format": fmt, "publish_date": day.isoformat(), "slot": slot, "category": cat}
    return system, user, meta


def _stamp(payload: dict, meta: dict) -> dict:
    payload["schema_version"] = "1.0"
    payload["format"] = meta["format"]
    payload["publish_date"] = meta["publish_date"]
    payload["slot"] = meta["slot"]
    payload["post_id"] = meta["publish_date"].replace("-", "") + "-" + meta["format"]
    payload.pop("affiliate", None)
    for k in ("ai_label_required", "ai_label_reason", "publish_mode", "checks"):
        payload.get("compliance", {}).pop(k, None)
    return payload


def _fallback(fmt: str, meta: dict, hooks: list[str], cfg: dict) -> dict | None:
    """Fallback asset pool: evergreen, pre-validated payloads re-dated for today."""
    for path in sorted(FALLBACK_DIR.glob(f"*format_{fmt.lower()}*.json")):
        cand = _stamp(json.loads(path.read_text(encoding="utf-8")), meta)
        cand, rep = validate(cand, hooks, cfg)
        if rep.ok:
            cand["_source"] = f"fallback:{path.name}"
            return cand
    return None


# ------------------------------------------------------------------ main entry
def generate(fmt: str, day: date, research_brief: str = "", offline: Path | None = None,
             commit: bool = True) -> tuple[dict, list[str]]:
    cfg = settings()
    system, user, meta = build_prompts(fmt, day, research_brief, cfg)
    hooks = recent_hooks(cfg["compliance"]["history_days_for_similarity"], day)
    log: list[str] = []
    payload = None

    attempts = 1 if offline else cfg["llm"]["max_attempts_per_post"]
    feedback = ""
    for i in range(attempts):
        try:
            if offline:
                raw, prov = json.loads(Path(offline).read_text(encoding="utf-8")), "offline"
            else:
                raw, prov = chat_json(system, user + feedback, cfg["llm"])
        except LLMError as exc:
            log.append(f"attempt {i + 1}: {exc}")
            break
        cand, rep = validate(_stamp(copy.deepcopy(raw), meta), hooks, cfg)
        log.append(f"attempt {i + 1} via {prov}: {'PASS' if rep.ok else 'FAIL'} {rep.errors[:6]}")
        if rep.ok:
            payload = cand
            payload["_warnings"] = rep.warnings
            break
        feedback = ("\n\nYOUR PREVIOUS JSON FAILED THESE CHECKS. Return a corrected full JSON object:\n- "
                    + "\n- ".join(rep.errors[:12]))

    if payload is None:
        payload = _fallback(fmt, meta, hooks, cfg)
        log.append("used fallback pool" if payload else "fallback pool exhausted")
        if payload is None:
            return {}, log

    payload = apply_affiliate(payload, commit=commit)
    arep = validate_affiliate(payload)
    if not arep.ok:
        log.append(f"affiliate check failed: {arep.errors}")
        payload["affiliate"] = None
    if commit:
        remember_hook(payload)
    return payload, log


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", required=True, choices=["A", "B", "C"])
    ap.add_argument("--date", default=(date.today() + timedelta(days=1)).isoformat())
    ap.add_argument("--research", default="", help="path to research brief text file")
    ap.add_argument("--offline", default=None, help="use this JSON file instead of calling an LLM")
    ap.add_argument("--out", default="out")
    ap.add_argument("--print-prompt", action="store_true")
    ap.add_argument("--no-commit", action="store_true")
    a = ap.parse_args(argv)
    day = date.fromisoformat(a.date)
    brief = Path(a.research).read_text(encoding="utf-8") if a.research else ""
    if a.print_prompt:
        s, u, _ = build_prompts(a.format, day, brief, settings())
        print(s, "\n\n=====\n\n", u)
        return 0
    payload, log = generate(a.format, day, brief, Path(a.offline) if a.offline else None, commit=not a.no_commit)
    print("\n".join(log), file=sys.stderr)
    if not payload:
        return 2
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"{payload['post_id']}.json"
    dest.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(dest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
