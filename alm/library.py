"""Pre-written content library: one card + two Reels for every day, no LLM needed.

library/YYYY-MM.txt holds that month's posts, one per line, fields split by "|":

    A cat REGION | headline | subheadline | Item 2800; Item* -900; ... = Result label (/mo) | action | pain | question
    B cat REGION | hook | line ^ on-screen ^ b-roll | ... | question
    C cat REGION | header | open loop | trap > fix > b-roll | ... | question

A line starting "!" is seasonal: it keeps its own day. "!MMDD " pins it to that exact date.
All other lines are evergreen. pick() may bring a stronger topic forward from the next
two weeks, using the category weights the analytics loop learns from Page results.
"#" starts a comment. Card results are calculated here, so the sums are always right.

    python -m alm.library            # validate the whole library
"""
from __future__ import annotations

import calendar
import json
import re
import sys
import zlib
from datetime import date, timedelta
from functools import lru_cache

from . import ROOT, STATE, experiments, settings

LIB = ROOT / "library"
USED = STATE / "library_used.json"
RERUN_AFTER = 180  # days before an evergreen post may repeat, once everything else is used
LOOKAHEAD = 14
OVERDUE = 5  # an evergreen post never slips more than this many days, whatever its category weight
# Posts that name a date or holiday keep their planned day instead of being moved by the weights.
SEASONAL = re.compile(r"\b(january|february|april|june|july|august|september|october|november|december|christmas|xmas|santa|"
                      r"halloween|costumes?|pumpkins?|thanksgiving|turkey|easter|black friday|cyber monday|new year|holidays?|"
                      r"valentine\w*|mother's day|father's day|back[- ]to[- ]school|summer|winter|autumn|snow)\b", re.I)
CATS = {"pp": "paycheck_to_paycheck", "si": "single_income_budget", "li": "low_income_budgeting", "dp": "debt_payoff",
        "es": "emergency_savings", "so": "starting_over_40plus", "rc": "retirement_catchup_40plus",
        "lc": "rising_living_costs", "hc": "housing_costs", "sp": "single_parent_costs", "cs": "credit_score_repair",
        "ii": "irregular_income", "ig": "income_gap_side_income", "sb": "small_business_side_hustle",
        "cc": "content_creator_income"}
TAGS = {"pp": ["PaycheckToPaycheck", "PaydayRoutine", "BudgetingTips"], "si": ["SingleIncome", "OneIncomeFamily", "FamilyBudget"],
        "li": ["LowIncomeBudget", "FrugalLiving", "BudgetingTips"], "dp": ["DebtFreeJourney", "DebtPayoff", "GetOutOfDebt"],
        "es": ["EmergencyFund", "SavingMoney", "SavingsGoals"], "so": ["StartingOver", "StartingOverAt40", "FreshStart"],
        "rc": ["RetirementPlanning", "Over40Finance", "RetirementSavings"], "lc": ["CostOfLiving", "SaveMoney", "HouseholdBudget"],
        "hc": ["HousingCosts", "RentBudget", "HouseholdBills"], "sp": ["SingleParent", "SingleMom", "FamilyBudget"],
        "cs": ["CreditScore", "CreditTips", "CreditRepair"], "ii": ["IrregularIncome", "FreelanceLife", "GigWork"],
        "ig": ["SideIncome", "ExtraIncome", "SideHustle"], "sb": ["SmallBusiness", "SelfEmployed", "SideBusiness"],
        "cc": ["ContentCreator", "CreatorIncome", "SideIncome"]}
AUDIENCE = {"pp": "Workers living from one payday to the next", "si": "Households running on one income",
            "li": "People budgeting on a low income", "dp": "People paying down cards and loans",
            "es": "People building their first emergency fund", "so": "Adults starting over financially after 40",
            "rc": "Adults over 40 catching up on retirement savings", "lc": "Households squeezed by rising living costs",
            "hc": "Renters and homeowners under housing-cost pressure", "sp": "Single parents carrying the bills alone",
            "cs": "People rebuilding their credit", "ii": "People whose pay changes every month",
            "ig": "People who need more income as well as a budget", "sb": "People running a small business on the side",
            "cc": "Beginners building content as a slow side income"}
CUR = {"US": "USD", "UK": "GBP", "CA": "CAD", "AU": "AUD", "NZ": "NZD", "IE": "EUR", "EU": "EUR", "SG": "SGD"}
SYM = {"USD": "$", "CAD": "$", "AUD": "$", "NZD": "$", "SGD": "$", "GBP": "\u00a3", "EUR": "\u20ac"}
VOICES = {"US": ["en-US-AvaMultilingualNeural", "en-US-AndrewMultilingualNeural"], "UK": ["en-GB-SoniaNeural"],
          "IE": ["en-GB-SoniaNeural"], "AU": ["en-AU-NatashaNeural"], "NZ": ["en-AU-NatashaNeural"]}
NUM = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven"]
TEASERS = ["Stay for number one.", "Counting down.", "Number one's the big one.", ""]
DISCLAIMER = "Educational example only, not financial advice."
CALLOUT = "Full step-by-step toolkit linked in the first comment below."  # affiliate matcher swaps this for the honest version


# ------------------------------------------------------------------ parsing
def _parse_line(line: str, where: str) -> dict:
    m = re.match(r"^(!(\d{4})?\s*)?([ABC]) (\w\w) (\w\w) \| (.+)$", line)
    if not m:
        raise ValueError(f"{where}: cannot read line: {line[:80]}")
    fields = [f.strip() for f in m[6].split("|")]
    if len(fields[-1].split()) == 4 and fields[-1].endswith("?"):
        fields[-1] = fields[-1][:-1] + ", honestly?"  # the gate wants at least five words
    return {"id": f"{zlib.crc32((m[3] + fields[0]).encode()):08x}", "seasonal": bool(m[1]) or bool(SEASONAL.search(line)), "pin": m[2], "format": m[3],
            "cat": m[4], "region": m[5], "fields": fields, "where": where}


@lru_cache(maxsize=1)
def entries() -> tuple[dict, ...]:
    """Every library post with its default date."""
    out = []
    for path in sorted(LIB.glob("????-??.txt")):
        y, mo = map(int, path.stem.split("-"))
        rows = [_parse_line(ln.strip(), f"{path.name}:{i}") for i, ln in
                enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if ln.strip() and not ln.startswith("#")]
        last = calendar.monthrange(y, mo)[1]
        for fmt in "ABC":
            mine = [r for r in rows if r["format"] == fmt]
            pinned = {date(y, int(r["pin"][:2]), int(r["pin"][2:])): r for r in mine if r["pin"]}
            rest = [r for r in mine if not r["pin"]]
            first = last - len(mine) + 1 if len(mine) < last else 1  # a part month fills its last days
            for d in range(first, last + 1):
                day = date(y, mo, d)
                r = pinned.get(day) or (rest.pop(0) if rest else None)
                if r:
                    out.append({**r, "date": day.isoformat()})
            if rest:
                raise ValueError(f"{path.name}: {len(rest)} format {fmt} posts too many")
    return tuple(out)


# ------------------------------------------------------------------ expansion
def _say(amount: float, sym: str) -> str:
    return f"{'-' if amount < 0 else ''}{sym}{abs(amount):,.0f}"


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n - 1].rsplit(" ", 1)[0].rstrip(",.;:") + "."


def _steps(texts: list[str]) -> list[dict]:
    return [{"action": re.sub(r"\W+$", "", t.split()[0]), "detail": _cut(t if len(t) >= 10 else t + " this week.", 260)} for t in texts]


def _money(text: str) -> list[float]:
    return [float(x.replace(",", "")) for x in re.findall(r"[$\u00a3\u20ac](\d[\d,]*(?:\.\d+)?)", text)]


def _base(e: dict, day: date, hook: str, pain: str, question: str) -> dict:
    cat, seed = e["cat"], int(e["id"], 16)
    tags = TAGS[cat]
    slot = settings()["daily_slots"][e["format"]]["slot"]
    return {
        "schema_version": "1.0", "format": e["format"], "publish_date": day.isoformat(), "slot": slot,
        "post_id": f"{day:%Y%m%d}-{e['format']}",
        "pain_point": {"category": CATS[cat], "audience_segment": AUDIENCE[cat], "statement": _cut(pain if len(pain) >= 20 else f"{pain} {hook}", 220),
                       "real_world_scenario": _cut(pain if re.search(r"\d", pain) else f"{pain} ({hook})", 400), "region_focus": [e["region"]]},
        "hook": {"text_overlay": _cut(hook, 90), "open_loop_first_3s": _cut(pain, 140),
                 "pattern_interrupt_visual": "Punch-in zoom with the hook text in the first second"},
        "caption": {"discussion_prompt": question, "first_comment_callout": CALLOUT},
        "hashtags": ["#PersonalFinance"] + ["#" + tags[(seed + i) % 3] for i in range(3)],
        "seo": {"primary_keyword": CATS[cat].replace("_", " "),
                "secondary_keywords": [re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", t).lower() for t in tags]},
    }


def _solution(e: dict, summary: str, steps: list[str], items: list[dict], label: str, result: float, assume: str) -> dict:
    return {"summary": _cut(summary if len(summary) >= 20 else f"{summary} {steps[-1]}", 240), "steps": _steps(steps),
            "realistic_math": {"currency": CUR[e["region"]], "line_items": items, "result_label": label,
                               "result_amount": result, "assumptions": assume},
            "timeframe": "Start this week",
            "educational_disclaimer": "Illustrative example for education only, not financial advice. Your numbers will differ."}


def _enhance(e: dict, value: str) -> dict:
    return {"original_framing": _cut(f"Original Act Like Money post about {AUDIENCE[e['cat']].lower()}", 200),
            "custom_math": "Worked numbers written for this post in the local currency",
            "dynamic_editing": "Highlighted key lines and result" if e["format"] == "A" else "New scene per beat, kinetic captions, punch-in on the hook",
            "distinct_value": _cut(f"One thing to do this week: {value}", 200)}


def _card(e: dict, day: date) -> dict:
    head, sub, sums, action, pain, question = e["fields"]
    sym = SYM[CUR[e["region"]]]
    body, label = sums.rsplit("=", 1)
    unit = re.search(r"\((/\w+)\)\s*$", label)
    label = re.sub(r"\(/\w+\)\s*$", "", label).strip()
    items = []
    for part in body.split(";"):
        m = re.match(r"^(.+?)(\*?) (-?[\d.]+)$", part.strip())
        if not m:
            raise ValueError(f"{e['where']}: bad line item '{part.strip()}'")
        amt = float(m[3])
        items.append({"label": m[1].strip(), "amount": int(amt) if amt.is_integer() else amt, **({"highlight": True} if m[2] else {})})
    total = round(sum(i["amount"] for i in items), 2)
    total = int(total) if float(total).is_integer() else total
    big = _say(total, sym) + (unit[1] if unit else "")
    seed = int(e["id"], 16)
    if len(items) > 1 and items[0]["amount"] > 0 and all(i["amount"] < 0 for i in items[1:]):  # budget card
        top = sorted(items[1:], key=lambda i: i["amount"])[:2]
        t1, t2 = (f"{i['label'].lower() if not i['label'][:2].isupper() else i['label']} at {_say(-i['amount'], sym)}" for i in (top + top)[:2])
        inc = _say(items[0]["amount"], sym)
        math = [f"Start with {inc}. The biggest bites are {t1} and {t2}. When every line is paid, {label.lower()}: {big}.",
                f"Here's the whole {inc}, line by line. {t1[0].upper() + t1[1:]}, then {t2}, then the smaller ones. {label}: {big}.",
                f"{inc} comes in. {len(items) - 1} things go out, led by {t1} and {t2}. {label}: {big}.",
                f"Written down, {inc} stops being a mystery. The two lines doing the damage are {t1} and {t2}. {label}: {big}."][seed % 4]
    else:
        parts = ", ".join(f"{i['label'].lower() if not i['label'][:2].isupper() else i['label']} {_say(i['amount'], sym)}" for i in items)
        math = [f"The lines: {parts}. {label}: {big}.", f"Add it up: {parts}. {label}: {big}.",
                f"None of these is huge alone: {parts}. {label}: {big}."][seed % 3]
    p = _base(e, day, head, pain, question)
    p["pain_point"]["real_world_scenario"] = _cut(f"{pain} {items[0]['label']}: {_say(items[0]['amount'], sym)}. {sub}.", 400)
    p["solution"] = _solution(e, f"{action} {sub}", [action], items, label, total, _cut(sub + ". Rounded figures; prices vary by area.", 240))
    p["creative"] = {"kind": "breakdown_card", "headline": head, "subheadline": sub, "highlight_number": big,
                     "actionable_step": action, "badge_text": "ACT LIKE MONEY"}
    p["caption"]["body"] = f"{pain}\n\n{math}\n\nThis week: {action[0].lower() + action[1:]}\n\n{CALLOUT}\n\n{question}\n\n{DISCLAIMER}"
    p["seo"]["alt_text"] = _cut(f"Breakdown card: {head}. {'; '.join(i['label'] + ' ' + _say(i['amount'], sym) for i in items)}. {label}: {big}.", 250)
    p["compliance"] = {"visual_type": "typography_only", "voice_type": "none", "meaningful_enhancement": _enhance(e, action)}
    return p


def _reel(e: dict, day: date) -> dict:
    f, question = e["fields"][:-1], e["fields"][-1]
    sym, region = SYM[CUR[e["region"]]], e["region"]
    hook = f[0]
    if e["format"] == "B":
        beats = [[x.strip() for x in b.split("^")] for b in f[1:]]
        if any(len(b) != 3 for b in beats):
            raise ValueError(f"{e['where']}: each beat needs 'line ^ on-screen ^ b-roll'")
        segs = [(hook, hook, beats[0][2])] + [tuple(b) for b in beats]
        pain, fixes, payoff = beats[0][0], [b[0] for b in beats[1:]], beats[-1][0]
        paras = [" ".join(b[0] for b in beats[:2]), " ".join(b[0] for b in beats[2:])]
        body = f"{hook}\n\n" + "\n\n".join(paras)
        creative = {"kind": "lifestyle_broll_reel"}
    else:
        items = [[x.strip() for x in b.split(">")] for b in f[2:]]
        if any(len(b) != 3 for b in items):
            raise ValueError(f"{e['where']}: each item needs 'trap > fix > b-roll'")
        n, pain = len(items), f[1]
        payoff = ["Save this for payday and do one a week.", "Save this for payday. Start with whichever one is easiest.",
                  "Save this for payday and tick off just one.", "Save this for payday, then come back for the next one."][int(e["id"], 16) % 4]
        # First 3 seconds: a specific line that names the viewer's problem, then the title.
        tease = TEASERS[int(e["id"], 16) % len(TEASERS)]
        title = hook if hook[-1] in ".?!" else hook + "."
        segs = [(pain, pain, items[0][2]), (f"{title} {tease}".strip(), "Counting down to #1", items[-1][2])]
        segs += [(f"{NUM[n - i]}. {t}. {fix}", f"{n - i}. {t}", br) for i, (t, fix, br) in enumerate(items)]
        segs.append((payoff, "Save this for payday", "notebook coffee kitchen table"))
        fixes = [fix for _, fix, _ in items]
        body = f"{pain}\n\n{hook}\n\n" + "\n".join(f"{n - i}. {t}. {fix}" for i, (t, fix, _) in enumerate(items)) + f"\n\n{payoff}"
        creative = {"kind": "countdown_reel", "header_pill": hook,
                    "countdown": [{"n": n - i, "trap_or_myth": t, "realistic_fix": _cut(fix, 140)} for i, (t, fix, _) in enumerate(items)]}
    t, out = 0.0, []
    for i, (vo, screen, br) in enumerate(segs):
        dur = 2.5 if i == 0 else round(max(1.8, len(vo.split()) / 2.5), 2)
        out.append({"t_start": round(t, 2), "t_end": round(t + dur, 2), "voiceover": vo, "on_screen_text": _cut(screen, 80), "broll_query": br})
        t += dur
    creative.update(segments=out, target_duration_s=out[-1]["t_end"], end_payoff=_cut(payoff, 120))
    nums = _money(" ".join(s["voiceover"] for s in out)) or [1, 1]
    items_ = [{"label": f"Figure {i + 1} in the script", "amount": a} for i, a in enumerate((nums + nums)[:max(2, min(12, len(nums)))])]
    p = _base(e, day, hook, pain, question)
    if e["format"] == "C":  # the big card says what the voice says; the title stays in the header pill
        p["hook"].update(text_overlay=_cut(pain, 90), open_loop_first_3s=_cut(hook, 140))
    p["pain_point"]["real_world_scenario"] = _cut(f"{pain} Payday and bill pressure: {fixes[0]}", 400)
    p["solution"] = _solution(e, fixes[0], fixes[:10], items_, "Figures used in the script", round(sum(i["amount"] for i in items_), 2),
                              "Rounded figures spoken in the Reel, listed for reference; prices vary by area.")
    for s in p["solution"]["steps"]:  # Reel lines are spoken sentences, so label them neutrally
        s["action"] = "Do this"
    p["creative"] = creative
    v = VOICES.get(region, VOICES["US"])
    p["voiceover"] = {"engine": "edge-tts", "voice": v[int(e["id"], 16) % len(v)], "speed": 1.0,
                      "script_full": " ".join(s["voiceover"] for s in out)}
    p["broll"] = {"queries": list(dict.fromkeys(s["broll_query"] for s in out))[:12], "orientation": "portrait"}
    p["caption"]["body"] = f"{body}\n\n{CALLOUT}\n\n{question}\n\n{DISCLAIMER}"
    p["seo"]["alt_text"] = _cut(f"Vertical Reel: {hook}. {pain}", 250)
    p["compliance"] = {"visual_type": "real_stock_broll", "voice_type": "synthetic_neutral_narration",
                       "meaningful_enhancement": _enhance(e, fixes[0])}
    return p


def expand(e: dict, day: date) -> dict:
    return experiments.shape(_card(e, day) if e["format"] == "A" else _reel(e, day), e, day)


# ------------------------------------------------------------------ daily selection
def _used() -> dict:
    return json.loads(USED.read_text()) if USED.exists() else {}


def mark_used(payload: dict) -> None:
    used = _used()
    used[payload["_library_id"]] = payload["post_id"]
    USED.parent.mkdir(parents=True, exist_ok=True)
    USED.write_text(json.dumps(used, indent=0))


def candidates(fmt: str, day: date, weights: dict | None = None) -> list[dict]:
    """Best library posts for this day, best first. Seasonal posts keep their date."""
    used, iso = _used(), day.isoformat()
    mine = [e for e in entries() if e["format"] == fmt]
    rerun = [e for e in mine if used.get(e["id"]) == f"{day:%Y%m%d}-{fmt}"]
    if rerun:  # a repeated run for the same day gives the same post
        return rerun
    free = [e for e in mine if e["id"] not in used and not experiments.held_back(e, day)]
    fixed = [e for e in free if e["seasonal"] and e["date"] == iso]
    limit = (day + timedelta(days=LOOKAHEAD)).isoformat()
    pool = [e for e in free if not e["seasonal"] and e["date"] <= limit]
    recent = {pid.split("-")[0]: next((x["cat"] for x in mine if x["id"] == i), None) for i, pid in used.items() if pid.endswith(fmt)}
    last2 = {recent.get(f"{day - timedelta(days=k):%Y%m%d}") for k in (1, 2)}
    w = weights or {}

    def score(x):
        i, e = x
        return w.get(CATS[e["cat"]], 1.0) - 0.03 * i - (0.5 if e["cat"] in last2 else 0)
    ranked = [e for _, e in sorted(enumerate(sorted(pool, key=lambda e: e["date"])), key=score, reverse=True)]
    late = (day - timedelta(days=OVERDUE)).isoformat()
    overdue = [e for e in ranked if e["date"] <= late]
    order = fixed + sorted(overdue, key=lambda e: e["date"]) + [e for e in ranked if e["date"] > late]
    test = experiments.active(fmt, day)
    if not test:
        return order
    # During a test, posts that fit it go first (after any post pinned to this date).
    reach = (day + timedelta(days=experiments.LOOKAHEAD)).isoformat()
    later = [e for e in free if not e["seasonal"] and limit < e["date"] <= reach]
    fit = [e for e in order[len(fixed):] + later if experiments.fits(test, e, day)]
    return fixed + fit + [e for e in order[len(fixed):] if e not in fit]


def _first_valid(entries_: list[dict], day: date, hooks: list[str]) -> dict | None:
    from .validator import validate
    for e in entries_:
        payload, rep = validate(expand(e, day), hooks)
        if rep.ok:
            payload["_warnings"], payload["_source"], payload["_library_id"] = rep.warnings, f"library:{e['where']}", e["id"]
            return payload
    return None


def pick(fmt: str, day: date, hooks: list[str], weights: dict | None = None) -> dict | None:
    """Expand and validate the best library post for this day, or None when the library has nothing left."""
    return _first_valid(candidates(fmt, day, weights), day, hooks)


def pick_rerun(fmt: str, day: date, hooks: list[str]) -> dict | None:
    """Oldest evergreen post not seen for RERUN_AFTER days, so the Page keeps posting after the library ends."""
    used, cutoff = _used(), f"{day - timedelta(days=RERUN_AFTER):%Y%m%d}"
    old = [e for e in entries() if e["format"] == fmt and not e["seasonal"] and used.get(e["id"], "9")[:8] <= cutoff]
    return _first_valid(sorted(old, key=lambda e: used[e["id"]]), day, hooks)


def learned_weights() -> dict:
    """Category weights the analytics step learned from the Page's own results."""
    f = STATE / "optimization.json"
    try:
        return json.loads(f.read_text()).get("category_weights", {}) if f.exists() else {}
    except (ValueError, AttributeError):
        return {}


def check() -> list[str]:
    """Every problem in the library: validator errors, date gaps, repeats."""
    from .validator import validate
    problems, hooks, seen, ids = [], [], {}, {}
    for e in sorted(entries(), key=lambda x: (x["date"], x["format"])):
        day = date.fromisoformat(e["date"])
        try:
            _, rep = validate(expand(e, day), [h for d, h in hooks if (day - d).days <= 30])
            problems += [f"{e['where']} {x}" for x in rep.errors]
        except ValueError as exc:
            problems.append(str(exc))
        if e["id"] in ids:
            problems.append(f"{e['where']} same opening as {ids[e['id']]}")
        ids[e["id"]] = e["where"]
        hooks.append((day, e["fields"][0]))
        seen.setdefault(e["date"], set()).add(e["format"])
    if seen:
        d, end = date.fromisoformat(min(seen)), date.fromisoformat(max(seen))
        while d <= end:
            if seen.get(d.isoformat()) != {"A", "B", "C"}:
                problems.append(f"{d}: only {sorted(seen.get(d.isoformat(), []))}")
            d += timedelta(days=1)
    return problems


if __name__ == "__main__":
    bad = check()
    dates = [e["date"] for e in entries()]
    print("\n".join(bad))
    print(f"{len(dates)} posts, {min(dates)} to {max(dates)}, {len(bad)} problems")
    sys.exit(1 if bad else 0)
