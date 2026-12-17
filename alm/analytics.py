"""Daily Analytics & SEO Self-Optimization Loop.

Reads per-post metrics through the official Buffer API, joins them to what we
published (state/published.json), and updates state/optimization.json:
- category_weights: pain categories that earn more views get picked more often
- best_slots: which posting window performs best per format (advisory)
- notes: plain-language guidance injected into tomorrow's prompts
- page_seo_suggestion: suggested Page bio/keywords for the human gate (never auto-applied;
  changing Page settings is an account change a person makes)
Never blocks publishing: any failure leaves the previous optimization file in place.
"""
from __future__ import annotations

import json
from collections import defaultdict
from statistics import mean

from . import STATE

OPT = STATE / "optimization.json"
PUBLISHED = STATE / "published.json"
VIEW_KEYS = ("view", "reach", "impression", "play")
ENG_KEYS = ("reaction", "like", "comment", "share", "save", "engagement", "click")


def _score(metrics: list[dict]) -> tuple[float, float]:
    views = sum(float(m.get("value") or 0) for m in metrics if any(k in (m.get("name") or "").lower() for k in VIEW_KEYS))
    eng = sum(float(m.get("value") or 0) for m in metrics if any(k in (m.get("name") or "").lower() for k in ENG_KEYS))
    return views, eng


def optimize(nodes: list[dict]) -> dict:
    pub = {p["buffer_id"]: p for p in (json.loads(PUBLISHED.read_text()) if PUBLISHED.exists() else [])}
    rows = []
    for n in nodes:
        meta = pub.get(n["id"])
        if not meta:
            continue
        v, e = _score(n.get("metrics") or [])
        rows.append({**meta, "views": v, "eng": e, "eng_rate": e / v if v else 0})
    prev = json.loads(OPT.read_text()) if OPT.exists() else {}
    if len(rows) < 6:
        return prev  # not enough data yet

    by_cat, by_slot, by_fmt = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r["views"])
        by_slot[(r["format"], r["slot"])].append(r["views"])
        by_fmt[r["format"]].append(r)
    overall = mean(r["views"] for r in rows) or 1
    weights = dict(prev.get("category_weights", {}))
    for cat, vs in by_cat.items():
        ratio = mean(vs) / overall
        weights[cat] = round(0.7 * weights.get(cat, 1.0) + 0.3 * max(0.3, min(2.5, ratio)), 3)  # smoothed

    top = sorted(rows, key=lambda r: r["views"], reverse=True)[:3]
    low = sorted(rows, key=lambda r: r["views"])[:3]
    notes = [f"Top hooks lately (learn the pattern, don't copy): {', '.join(repr(t['hook']) for t in top)}",
             f"Weakest hooks lately (avoid this style): {', '.join(repr(t['hook']) for t in low)}"]
    for fmt, rs in by_fmt.items():
        notes.append(f"Format {fmt}: avg {mean(r['views'] for r in rs):,.0f} views, "
                     f"engagement rate {mean(r['eng_rate'] for r in rs):.1%} over {len(rs)} posts")
    best_cat = max(by_cat, key=lambda c: mean(by_cat[c]))
    opt = {
        "category_weights": weights,
        "best_slots": {f"{f}:{s}": round(mean(v)) for (f, s), v in by_slot.items()},
        "notes": notes,
        "daily_view_avg": round(sum(r["views"] for r in rows) / max(1, len({r['dueAt'][:10] for r in rows}))),
        "page_seo_suggestion": {
            "bio": "Real money fixes for one-income households, paycheck-to-paycheck budgets and starting over after 40. Education, not financial advice.",
            "keywords": sorted({best_cat.replace('_', ' '), "single income budget", "paycheck to paycheck",
                                "starting over at 40", "budgeting on a low income"}),
        },
    }
    OPT.parent.mkdir(parents=True, exist_ok=True)
    OPT.write_text(json.dumps(opt, indent=2))
    return opt


def run() -> dict:
    try:
        from .buffer_client import fetch_metrics
        return optimize(fetch_metrics())
    except Exception as exc:  # noqa: BLE001 - analytics must never stop uploads
        return {"error": str(exc)[:300]}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
