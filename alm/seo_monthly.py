"""Monthly SEO refresh (runs on the 1st of each month).

Builds state/seo_keywords.json from public, official feeds only:
- Google Trends trending-search RSS for the Tier-1/2 markets (US, GB, CA, AU, NZ, IE, SG)
- Reddit finance subreddit RSS (what people actually ask)
- the Page's own best performers (state/optimization.json)
The prompt engine then weaves these phrases naturally into captions and
hashtags for the month. It also drafts a refreshed Page bio for the owner to
paste (changing Page settings needs an extra permission and a human eye).
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import date

from . import STATE, research

SEO = STATE / "seo_keywords.json"
TIER_GEOS = ["US", "GB", "CA", "AU", "NZ", "IE", "SG"]
EVERGREEN = ["single income budget", "paycheck to paycheck", "low income budgeting", "get out of debt",
             "emergency fund", "starting over at 40", "cost of living", "save money on groceries",
             "budget for single parents", "side income"]
STOP = set("the a an and or to of in on for with my is are i you your how what why do does can it this that at be "
           "from by as me we our just not no so if was have has get got im i'm its it's about will should any".split())


def _phrases(titles: list[str]) -> Counter:
    c = Counter()
    for t in titles:
        words = [w for w in re.findall(r"[a-z0-9']+", t.lower().split("] ", 1)[-1]) if w not in STOP]
        for n in (2, 3):
            for i in range(len(words) - n + 1):
                g = " ".join(words[i:i + n])
                if research.FINANCE_WORDS.search(g):
                    c[g] += 1
    return c


def run() -> dict:
    research.TREND_GEOS = TIER_GEOS
    # Phrases come from real questions in finance communities (Trends titles are mostly
    # news/films, e.g. "end credit scene", so they only count when a finance subreddit agrees)
    reddit = research.reddit_questions()
    trend = research.trends()
    titles = reddit + trend
    rc, tc = _phrases(reddit), _phrases(trend)
    counts = {p: n + tc.get(p, 0) for p, n in rc.items() if n >= 2}
    opt = json.loads((STATE / "optimization.json").read_text()) if (STATE / "optimization.json").exists() else {}
    best = [k for k in (opt.get("page_seo_suggestion") or {}).get("keywords", [])]
    trending = [p for p, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:10]]
    keywords = list(dict.fromkeys(best + trending + EVERGREEN))[:20]
    tags = ["#" + re.sub(r"[^A-Za-z0-9]", "", k.title()) for k in keywords[:12]]
    out = {
        "month": date.today().strftime("%Y-%m"),
        "markets": TIER_GEOS,
        "keywords": keywords,
        "hashtag_pool": [t for t in tags if 4 < len(t) < 30],
        "page_bio_suggestion": ("Real money fixes for one-income households: budgeting on a low income, "
                                "living paycheck to paycheck, getting out of debt and starting over after 40. "
                                "Education, not financial advice."),
        "sources_seen": len(titles),
    }
    SEO.parent.mkdir(parents=True, exist_ok=True)
    SEO.write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2))
    s = os.environ.get("GITHUB_STEP_SUMMARY")
    if s:
        with open(s, "a") as f:
            f.write(f"### SEO refresh {res['month']}\n**Keywords:** {', '.join(res['keywords'])}\n\n"
                    f"**Suggested Page bio (paste in Page settings if you like it):** {res['page_bio_suggestion']}\n")
