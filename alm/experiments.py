"""Follow lines and the 14-day tests from the January 2027 Page audit.

Shaping: library.py calls shape() on every library post. Each test changes one thing, and
versions alternate by publish date. A tested post carries `_experiment` in its saved payload.

Reporting: `python -m alm.experiments` runs daily in GitHub Actions. It reads results from
Facebook, saves them in state/experiments.json and, a few days after each test ends, opens a
GitHub issue with the result (GitHub emails issues to the repo owner). No LLM is involved.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from statistics import mean

from . import CONFIG, ROOT, STATE

FILE = CONFIG / "experiments.json"
EXTRA = ROOT / "library" / "tests.txt"
RESULTS = STATE / "experiments.json"
PAYLOADS = STATE / "payloads"
LOOKAHEAD = 45  # a test may look this far ahead for posts that fit it
SENSITIVE = re.compile(r"domestic violence|domestic abuse|suicid|hotline|helpline", re.I)  # no follow line here
AMOUNT = re.compile(r"[$\u00a3\u20ac]\d")

CAPTION = ["Follow Act Like Money if you're making one income stretch, one practical step at a time.",
           "Follow Act Like Money for everyday money steps that fit real life.",
           "Follow Act Like Money if you like plain numbers and one small step at a time."]
COMMENT = "Follow Act Like Money for more steps like this."
CARD_BAR = "Follow Act Like Money for budgets that fit real life"
TIPS = {
    "paycheck_to_paycheck": ["move next month's smallest bill out of your main account on payday, so it's already covered.",
                             "list the bills due before your next payday first. What's left is your real spending number."],
    "single_income_budget": ["give groceries and household items separate numbers. It shows which one is really growing.",
                             "agree one spending amount you'll both check in about first. It prevents most surprises."],
    "low_income_budgeting": ["plan three cheap dinners you already know how to cook before you write the shopping list.",
                             "shop once with a list, then freeze one portion for the day you're too tired to cook."],
    "debt_payoff": ["set the minimum payment on autopay, then send any extra by hand to one debt.",
                    "write each balance and its rate on one page. The next target is easier to pick."],
    "emergency_savings": ["name your savings pot after the thing it protects. It's harder to raid.",
                          "set the transfer for the day after payday, even if it's tiny."],
    "starting_over_40plus": ["list only the bills in your own name first. That's your real starting point.",
                             "keep your first new budget to five lines. You can add detail next month."],
    "retirement_catchup_40plus": ["check your current contribution rate before you change anything. Many people guess it wrong.",
                                  "check who's named as your beneficiary while you're logged in."],
    "rising_living_costs": ["compare the price per unit, not the price on the front of the shelf.",
                            "put renewal dates in your calendar three weeks early, so you have time to compare."],
    "housing_costs": ["ask for the average power and water bill before you compare two rentals.",
                      "photograph every room on the day you move in and keep the pictures with your lease."],
    "single_parent_costs": ["treat school costs as a small weekly bill, so trips don't land all at once.",
                            "keep one easy dinner in the freezer for the day everything runs late."],
    "credit_score_repair": ["read the whole report, not just the score. Errors hide in the details.",
                            "set a reminder a few days before each due date, as a backup to autopay."],
    "irregular_income": ["budget on your lowest recent month, and treat anything above it as extra.",
                         "move a slice for tax the same day you're paid."],
    "income_gap_side_income": ["write down the exact monthly gap first. A small target is easier to plan for.",
                               "count travel and supplies before you decide what an hour of work really pays."],
    "small_business_side_hustle": ["keep business money in its own account, even if it's only a little.",
                                   "write down your hours for one week before you change a price."],
    "content_creator_income": ["track which video people finish, not only which one they click.",
                               "set a monthly limit for gear before you start looking at it."],
}


# ------------------------------------------------------------------ plan
@lru_cache(maxsize=1)
def config() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def extras() -> dict:
    out = {"H": {}, "X": {}}
    for ln in EXTRA.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([HX]) ([0-9a-f]{8}) \| (.+)$", ln.strip())
        if m:
            out[m[1]][m[2]] = (m[3] if m[1] == "H" else
                               [tuple(x.strip() for x in beat.split("^")) for beat in m[3].split("|")])
        elif ln.strip() and not ln.startswith("#"):
            raise ValueError(f"tests.txt: cannot read line: {ln[:80]}")
    return out


def _start(t: dict) -> date:
    return date.fromisoformat(t["start"])


def _end(t: dict) -> date:
    return _start(t) + timedelta(days=t["days"] - 1)


def by_id(test_id: str) -> dict:
    return next(t for t in config()["tests"] if t["id"] == test_id)


def active(fmt: str, day: date) -> dict | None:
    return next((t for t in config()["tests"] if fmt in t["formats"] and _start(t) <= day <= _end(t)), None)


def arm(test: dict, day: date) -> str:
    return "AB"[(day - _start(test)).days % 2]


def _adopted(test_id: str, day: date) -> bool:
    t = by_id(test_id)
    return day > _end(t) and t.get("winner") == "B"


# ------------------------------------------------------------------ choosing posts
def _budget_card(e: dict) -> bool:
    """Income first, bills after it: the only cards with an income and an amount left."""
    if e["format"] != "A":
        return False
    amounts = [float(p.strip().rsplit(" ", 1)[1]) for p in e["fields"][2].rsplit("=", 1)[0].split(";")]
    return len(amounts) >= 3 and amounts[0] > 0 and all(a < 0 for a in amounts[1:]) and sum(amounts) > 0


def fits(test: dict, e: dict, day: date) -> bool:
    """Can this post be used in this test on this day? Both versions draw on comparable posts."""
    if test["id"] == "card_headline":
        return _budget_card(e)
    if test["id"] == "reel_opening":
        return e["id"] in extras()["H"]
    if test["id"] == "reel_length":
        return not e["seasonal"] and (e["id"] in extras()["X"]) == (arm(test, day) == "B")
    return True


def held_back(e: dict, day: date) -> bool:
    """Posts with special test wording wait for their test."""
    return ((e["id"] in extras()["H"] and day < _start(by_id("reel_opening")))
            or (e["id"] in extras()["X"] and day < _start(by_id("reel_length"))))


# ------------------------------------------------------------------ changing posts
def _retime(p: dict, segs: list[dict]) -> None:
    t = 0.0
    for i, s in enumerate(segs):
        dur = 2.5 if i == 0 else round(max(1.8, len(s["voiceover"].split()) / 2.5), 2)
        s["t_start"], s["t_end"] = round(t, 2), round(t + dur, 2)
        t += dur
    p["creative"]["segments"], p["creative"]["target_duration_s"] = segs, segs[-1]["t_end"]
    p["voiceover"]["script_full"] = " ".join(s["voiceover"] for s in segs)
    p["broll"]["queries"] = list(dict.fromkeys(s["broll_query"] for s in segs))[:12]


def _seg(voice: str, screen: str, broll: str) -> dict:
    return {"t_start": 0, "t_end": 0, "voiceover": voice, "on_screen_text": screen, "broll_query": broll}


def _headline_b(p: dict) -> None:
    from .library import SYM
    m = p["solution"]["realistic_math"]
    income = f"{SYM[m['currency']]}{m['line_items'][0]['amount']:,.0f}"
    left = f"{SYM[m['currency']]}{m['result_amount']:,.0f}"
    label = m["result_label"][0].lower() + m["result_label"][1:]
    if not label.startswith(("left", "yours", "still")):
        label = "left over"
    p["creative"]["headline"] = f"{income} comes in. {left} {label}."[:70]


def _add_follow(p: dict, e: dict) -> None:
    line = CAPTION[int(e["id"], 16) % len(CAPTION)]
    callout = p["caption"]["first_comment_callout"]
    p["caption"]["body"] = p["caption"]["body"].replace(callout, f"{line}\n\n{callout}", 1)
    p["_follow"] = CARD_BAR
    if e["format"] == "A":  # the card renderer prints it under the action step
        return
    pay = "paychecks" if e["region"] == "US" else "paycheques" if e["region"] == "CA" else "paydays"
    segs = p["creative"]["segments"]
    at = len(segs) - 1 if e["format"] == "C" else len(segs)  # right after the last useful point
    segs.insert(at, _seg(f"Follow Act Like Money for budgets that fit real {pay}.", "Follow Act Like Money", segs[at - 1]["broll_query"]))
    _retime(p, segs)


def _add_example(p: dict, e: dict) -> None:
    segs = p["creative"]["segments"]
    at = len(segs) - 1  # before the closing line
    segs[at:at] = [_seg(*beat) for beat in extras()["X"][e["id"]]]
    _retime(p, segs)


def shape(p: dict, e: dict, day: date) -> dict:
    """Apply the day's test version and the follow line to one library post."""
    test = active(e["format"], day)
    if test and not fits(test, e, day):
        test = None
    version = arm(test, day) if test else None

    def on(test_id: str) -> bool:
        return bool(test and test["id"] == test_id and version == "B") or _adopted(test_id, day)

    if on("card_headline") and _budget_card(e):
        _headline_b(p)
    if on("reel_opening") and e["id"] in extras()["H"]:
        p["hook"]["text_overlay"] = extras()["H"][e["id"]]
    if on("reel_length") and e["id"] in extras()["X"]:
        _add_example(p, e)
    follow_test = by_id("card_follow")
    if e["format"] == "A":
        follow = on("card_follow") or (day > _end(follow_test) and follow_test.get("winner") != "A")
    else:
        follow = day.isoformat() >= config()["follow_line"]["reels_from"]
    if follow and not SENSITIVE.search(" ".join(e["fields"])):
        _add_follow(p, e)
    if test:
        p["_experiment"] = {"id": test["id"], "version": version}
    return p


def add_comment_tip(p: dict) -> None:
    """Bonus tip and follow line at the top of the pinned comment; the affiliate text stays as it is."""
    aff = p.get("affiliate")
    if p.get("_follow") and aff:
        tips = TIPS[p["pain_point"]["category"]]
        tip = tips[date.fromisoformat(p["publish_date"]).toordinal() % len(tips)]
        aff["pinned_comment"] = f"Bonus tip: {tip} {COMMENT}\n\n{aff['pinned_comment']}"


# ------------------------------------------------------------------ results
def _tested_posts() -> list[dict]:
    """Tested posts that were really published, with their Facebook ids."""
    def read(name):
        f = STATE / name
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    follow = {x["post_id"]: x.get("fb_object_id") for x in read("followups.json")}
    out = []
    for x in read("published.json"):
        f = PAYLOADS / f"{x['post_id']}.json"
        if x.get("status") != "scheduled" or not f.exists():
            continue
        exp = json.loads(f.read_text(encoding="utf-8")).get("_experiment")
        if exp:
            out.append({"post_id": x["post_id"], "test": exp["id"], "version": exp["version"], "due": x["dueAt"],
                        "fb": x.get("fb_object_id") or follow.get(x["post_id"])})
    return out


def collect(now: datetime) -> dict:
    """Refresh saved numbers for the running test, or one that has just ended."""
    from . import meta_graph
    saved = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.exists() else {}
    saved.setdefault("posts", {}), saved.setdefault("follows", {}), saved.setdefault("reported", [])
    keep = {t["id"] for t in config()["tests"]
            if _start(t) <= now.date() <= _end(t) + timedelta(days=config()["settle_days"] + 7)}
    for x in _tested_posts():
        if x["test"] not in keep or not x["fb"] or datetime.fromisoformat(x["due"].replace("Z", "+00:00")) > now:
            continue
        row = saved["posts"].setdefault(x["post_id"], {"test": x["test"], "version": x["version"]})
        oid = meta_graph.full_id(x["fb"])
        viewers = meta_graph.post_viewers(oid)
        if viewers is not None:
            row["viewers"] = viewers
        if by_id(x["test"])["metric"] == "seconds":
            seconds = meta_graph.reel_average_seconds(oid)
            if seconds is not None:
                row["seconds"] = seconds
    if "card_follow" in keep:
        saved["follows"].update(meta_graph.daily_follows(_start(by_id("card_follow")), _end(by_id("card_follow"))))
    return saved


def summarise(test: dict, saved: dict) -> dict:
    """Compare the versions. A winner needs enough viewers on both sides and a clear lead."""
    out = {}
    for v in "AB":
        rows = [r for r in saved["posts"].values() if r["test"] == test["id"] and r["version"] == v and r.get("viewers") is not None]
        viewers, value = sum(r["viewers"] for r in rows), None
        if test["metric"] == "viewers" and rows:
            value = mean(r["viewers"] for r in rows)
        elif test["metric"] == "seconds":
            timed = [r for r in rows if r.get("seconds") is not None and r["viewers"]]
            if timed:
                value = sum(r["seconds"] * r["viewers"] for r in timed) / sum(r["viewers"] for r in timed)
        elif test["metric"] == "follows" and viewers:
            days = [d for d in saved["follows"] if _start(test) <= date.fromisoformat(d) <= _end(test)
                    and arm(test, date.fromisoformat(d)) == v]
            value = 1000 * sum(saved["follows"][d] for d in days) / viewers if days else None
        out[v] = {"posts": len(rows), "viewers": viewers, "value": value}
    a, b, trust = out["A"], out["B"], config()["trust"]
    out["winner"] = None
    if min(a["viewers"], b["viewers"]) >= trust["viewers_per_version"] and a["value"] is not None and b["value"] is not None:
        for v, mine, other in (("A", a, b), ("B", b, a)):
            if mine["value"] > 0 and mine["value"] >= other["value"] * (1 + trust["lead"]):
                out["winner"] = v
    return out


UNITS = {"viewers": "viewers per post", "follows": "new follows per 1,000 viewers", "seconds": "average seconds watched"}


def issue_text(test: dict, s: dict) -> tuple[str, str]:
    def row(v):
        r = s[v]
        value = "not available" if r["value"] is None else f"{r['value']:.1f}"
        return f"| {v}: {test[v.lower()]} | {r['posts']} | {r['viewers']:,} | {value} |"
    if s["winner"]:
        verdict = f"**Version {s['winner']} won.** It led by at least {config()['trust']['lead']:.0%}, with enough viewers on both sides."
    else:
        verdict = ("**No clear winner.** This test needed at least "
                   f"{config()['trust']['viewers_per_version']:,} viewers per version and a lead of {config()['trust']['lead']:.0%}. "
                   "Treat the numbers below as a hint only.")
    if test["id"] == "card_follow":
        after = ("The follow line stays on every card. To remove it, set this test's `winner` to `\"A\"` in "
                 "`config/experiments.json`. Follows are counted for the whole Page each day, so Reels on the same day are included.")
    elif test["id"] == "reel_length":
        after = ("Nothing has changed: Reels are back to their usual length. If the longer version won, the next Reels need "
                 "longer scripts. Facebook doesn't give this report a 1-minute view count, so check it in Meta Business Suite.")
    else:
        after = ("Nothing has changed: posts are back to version A. If version B won and you want to keep it, set this test's "
                 "`winner` to `\"B\"` in `config/experiments.json`. New posts follow that within about 10 days.")
    body = "\n".join([verdict, "", f"| Version | Posts | Viewers | {UNITS[test['metric']].capitalize()} |", "| --- | --- | --- | --- |",
                      row("A"), row("B"), "", after, "", "You can close this issue once you've read it."])
    return f"Test result: {test['name']}", body


def report(now: datetime | None = None) -> dict:
    from . import meta_graph
    from .token_health import _gh
    now = now or datetime.now(timezone.utc)
    if not meta_graph.has_page_token():
        return {"skipped": "no access to the Act Like Money Page"}
    saved, log = collect(now), {}
    for t in config()["tests"]:
        if now.date() < _start(t):
            continue
        s = summarise(t, saved)
        log[t["id"]] = s
        if now.date() > _end(t) + timedelta(days=config()["settle_days"]) and t["id"] not in saved["reported"]:
            title, body = issue_text(t, s)
            made = _gh("POST", "issues", json={"title": title, "body": body})
            if made and made.get("number"):
                saved["reported"].append(t["id"])
    RESULTS.write_text(json.dumps(saved, indent=1), encoding="utf-8")
    return log


def probe() -> dict:
    """Read-only check that Facebook returns every number the tests need."""
    from . import meta_graph
    if not meta_graph.has_page_token():
        return {"error": "no Page token"}
    today = date.today()
    pub = json.loads((STATE / "published.json").read_text())
    fu = {x["post_id"]: x.get("fb_object_id") for x in json.loads((STATE / "followups.json").read_text())}
    live = [x for x in pub if x["status"] == "scheduled" and x["dueAt"][:10] < today.isoformat()]
    out = {"follows": meta_graph.daily_follows(today - timedelta(days=20), today), "posts": []}
    for fmt in "ABC":
        for x in [x for x in live if x["format"] == fmt][-3:]:
            oid = meta_graph.full_id(x.get("fb_object_id") or fu.get(x["post_id"]) or "0")
            out["posts"].append({"post_id": x["post_id"], "viewers": meta_graph.post_viewers(oid),
                                 "seconds": None if fmt == "A" else meta_graph.reel_average_seconds(oid)})
    out["notes"] = meta_graph.LAST_VIEW_ERRORS[-20:]
    return out


if __name__ == "__main__":
    print(json.dumps(probe() if "--probe" in sys.argv else report(), indent=2))
