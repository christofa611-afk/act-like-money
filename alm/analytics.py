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


FOLLOWUPS = STATE / "followups.json"


def _graph_engagement() -> dict:
    """post_id -> engagement from the Page itself (reactions + 3x comments + 5x shares).

    Works on Buffer's free plan too, because it reads Facebook directly."""
    from . import meta_graph
    if not meta_graph.enabled():
        return {}
    fu = json.loads(FOLLOWUPS.read_text()) if FOLLOWUPS.exists() else []
    out = {}
    for it in fu[-60:]:
        oid = it.get("fb_object_id")
        if not oid:
            continue
        try:
            e = meta_graph.post_engagement(oid)
            out[it["post_id"]] = {"eng": e["reactions"] + 3 * e["comments"] + 5 * e["shares"],
                                  "views": meta_graph.post_views(oid)}
        except Exception:  # noqa: BLE001
            continue
    return out


def optimize(nodes: list[dict], graph_eng: dict | None = None) -> dict:
    graph_eng = graph_eng or {}
    published = json.loads(PUBLISHED.read_text()) if PUBLISHED.exists() else []
    by_buffer = {n["id"]: n for n in nodes}
    rows = []
    for meta in published:
        n = by_buffer.get(meta.get("buffer_id"))
        v, e = _score(n.get("metrics") or []) if n else (0.0, 0.0)
        g = graph_eng.get(meta["post_id"]) or {}
        e = max(e, float(g.get("eng", 0)))
        v = max(v, float(g.get("views", 0)))
        if not n and meta["post_id"] not in graph_eng:
            continue
        rows.append({**meta, "views": v, "eng": e, "eng_rate": e / v if v else 0})
    # Rank by views when Buffer reports them, otherwise by engagement read from the Page
    use_views = any(r["views"] for r in rows)
    for r in rows:
        r["perf"] = r["views"] if use_views else r["eng"]
    prev = json.loads(OPT.read_text()) if OPT.exists() else {}
    if len(rows) < 6:
        return prev  # not enough data yet

    by_cat, by_slot, by_fmt = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r["perf"])
        by_slot[(r["format"], r["slot"])].append(r["perf"])
        by_fmt[r["format"]].append(r)
    overall = mean(r["perf"] for r in rows) or 1
    weights = dict(prev.get("category_weights", {}))
    for cat, vs in by_cat.items():
        ratio = mean(vs) / overall
        weights[cat] = round(0.7 * weights.get(cat, 1.0) + 0.3 * max(0.3, min(2.5, ratio)), 3)  # smoothed

    top = sorted(rows, key=lambda r: r["perf"], reverse=True)[:3]
    low = sorted(rows, key=lambda r: r["perf"])[:3]
    notes = [f"Top hooks lately (learn the pattern, don't copy): {', '.join(repr(t['hook']) for t in top)}",
             f"Weakest hooks lately (avoid this style): {', '.join(repr(t['hook']) for t in low)}"]
    for fmt, rs in by_fmt.items():
        notes.append(f"Format {fmt}: avg {mean(r['views'] for r in rs):,.0f} views, "
                     f"engagement rate {mean(r['eng_rate'] for r in rs):.1%} over {len(rs)} posts")
    best_cat = max(by_cat, key=lambda c: mean(by_cat[c]))
    best_fmt = max(by_fmt, key=lambda f: mean(r["perf"] for r in by_fmt[f]))
    notes.append(f"DOUBLE DOWN: '{best_cat.replace('_', ' ')}' pains and Format {best_fmt} perform best right now; "
                 "lean into that angle and the structure of the top hooks, with a fresh, original example.")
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


TARGET_MONTHLY_VIEWS = 25_000
KPI = STATE / "kpi.json"


def _kpi(opt: dict) -> dict:
    """Track 28-day Page reach against the 25K floor and push the content harder when behind."""
    from datetime import date
    from . import meta_graph
    try:
        views = meta_graph.page_monthly_views() if meta_graph.enabled() else 0
    except Exception:  # noqa: BLE001
        views = 0
    hist = json.loads(KPI.read_text()) if KPI.exists() else []
    hist = [h for h in hist if h["date"] != date.today().isoformat()] + [{"date": date.today().isoformat(), "views_28d": views}]
    KPI.write_text(json.dumps(hist[-400:], indent=2))
    if views and views < TARGET_MONTHLY_VIEWS:
        note = (f"REACH BELOW TARGET ({views:,} of {TARGET_MONTHLY_VIEWS:,} views in 28 days): open with the most "
                "scroll-stopping, specific money moment in the first 1.5 s, use a number in the hook, keep reels "
                "under 35 s, and favour the best-performing topic above.")
        opt = {**opt, "notes": [note] + [n for n in opt.get("notes", []) if not n.startswith("REACH BELOW")]}
        OPT.write_text(json.dumps(opt, indent=2))
    opt["kpi_views_28d"] = views
    return opt


def run() -> dict:
    try:
        from .buffer_client import fetch_metrics
        try:
            nodes = fetch_metrics()
        except Exception:  # noqa: BLE001 - fall back to Page engagement only
            nodes = []
        opt = optimize(nodes, _graph_engagement())
        return _kpi(opt)
    except Exception as exc:  # noqa: BLE001 - analytics must never stop uploads
        return {"error": str(exc)[:300]}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
