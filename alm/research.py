"""Research & trend intelligence (cloud pipeline side).

Reads only official public feeds/APIs (no scraping, no logins):
- Reddit subreddit RSS feeds (top of the day) for real questions people ask
- Google Trends daily trending-search RSS per Tier-1/2 region
- YouTube Data API v3 search (optional, free quota) for viral hook phrasing
Output: a short brief that is injected into the Format A/B/C prompts.
Interactive research (Claude Desktop/Code) uses the fetch + DuckDuckGo/Brave MCP servers instead.

Usage: python -m alm.research > state/research_brief.txt
"""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET

import requests

UA = {"User-Agent": "ActLikeMoneyResearch/1.0 (RSS reader)"}
SUBREDDITS = ["personalfinance", "povertyfinance", "UKPersonalFinance", "PersonalFinanceCanada",
              "AusFinance", "singlemoms", "Frugal", "debtfree", "MiddleClassFinance"]
TREND_GEOS = ["US", "GB", "CA", "AU", "SG"]
FINANCE_WORDS = re.compile(r"\b(budget|debt|sav(e|ing)|paycheck|rent|bill|income|loan|credit|overdraft|grocer|"
                           r"mortgage|retire|401k|isa|super|pension|emergency|broke|afford|cost of living|tax)\b", re.I)


def _rss_titles(url: str, limit: int = 15) -> list[str]:
    try:
        r = requests.get(url, headers=UA, timeout=20)
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception:  # noqa: BLE001 - a dead feed must never stop the daily run
        return []
    titles = [el.text or "" for el in root.iter() if el.tag.endswith("title")]
    return [t.strip() for t in titles[1:limit + 1] if t.strip()]


def reddit_questions() -> list[str]:
    out = []
    for sub in SUBREDDITS:
        for t in _rss_titles(f"https://www.reddit.com/r/{sub}/top/.rss?t=day", 10):
            if FINANCE_WORDS.search(t):
                out.append(f"[r/{sub}] {t}")
    return out[:30]


def trends() -> list[str]:
    out = []
    for geo in TREND_GEOS:
        for t in _rss_titles(f"https://trends.google.com/trending/rss?geo={geo}", 25):
            if FINANCE_WORDS.search(t):
                out.append(f"[trends {geo}] {t}")
    return out[:15]


def youtube_hooks() -> list[str]:
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        return []
    out = []
    for q in ["single income budget", "living paycheck to paycheck", "starting over financially at 40"]:
        try:
            r = requests.get("https://www.googleapis.com/youtube/v3/search", timeout=20, params={
                "part": "snippet", "q": q, "type": "video", "order": "viewCount",
                "publishedAfter": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-01T00:00:00Z"),
                "maxResults": 8, "key": key})
            out += [f"[yt] {i['snippet']['title']}" for i in r.json().get("items", [])]
        except Exception:  # noqa: BLE001
            continue
    return out[:20]


def brief() -> str:
    parts = reddit_questions() + trends() + youtube_hooks()
    if not parts:
        return ""
    return ("Use these only as signals of what people are worried about. Do NOT copy titles; write original angles.\n"
            + "\n".join(f"- {p}" for p in parts))


if __name__ == "__main__":
    print(brief())
