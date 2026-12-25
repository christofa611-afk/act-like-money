"""Daily Meta token health check.

Meta tokens cannot be renewed by a robot: a user-based Page token has no
expiry date, but Meta cuts its *data access* 90 days after the owner was last
active with the app, and only the owner can re-approve it (a System User token
avoids that, but needs a Business-type app). So this job watches the token and,
21 days before anything lapses (or at once if it breaks), opens a GitHub issue,
which GitHub emails to the repo owner. The issue closes itself once healthy.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

import requests

from . import meta_graph

WARN_DAYS = 21
TITLE = "Action needed: renew the Meta (Facebook) token"
API = "https://api.github.com"


def _gh(method: str, path: str, **kw):
    tok, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not (tok and repo):
        return None
    r = requests.request(method, f"{API}/repos/{repo}/{path}", timeout=30,
                         headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}, **kw)
    return r.json() if r.content else None


def _open_issue() -> dict | None:
    for i in _gh("GET", "issues", params={"state": "open", "per_page": 50}) or []:
        if i.get("title") == TITLE:
            return i
    return None


def _when(ts) -> str:
    return "never" if not ts else datetime.fromtimestamp(ts, timezone.utc).strftime("%d %b %Y")


def check() -> dict:
    if not os.environ.get("META_PAGE_TOKEN"):
        return {"skipped": "no META_PAGE_TOKEN"}
    s = meta_graph.token_status()
    now, problems = time.time(), []
    if not s.get("valid"):
        problems.append("The token is no longer valid (expired, revoked or password changed).")
    if s.get("missing"):
        problems.append(f"Missing permissions: {', '.join(s['missing'])}.")
    if s.get("valid") and not meta_graph.has_page_token():
        problems.append("The token can't reach the Act Like Money Page (it was approved for a different Page), "
                        "so Reels, affiliate comments and pins are paused. When generating the token, tick Act Like Money.")
    if s.get("valid") and "read_insights" not in (s.get("granted") or []):
        s["advice"] = "Add read_insights to the token so the system can learn from views, not just reactions."
    for key, label in (("expires_at", "The token expires"), ("data_access_expires_at", "Meta data access ends")):
        ts = s.get(key) or 0
        if ts and ts - now < WARN_DAYS * 86400:
            problems.append(f"{label} on {_when(ts)}.")
    s["problems"] = problems
    issue = _open_issue()
    if problems:
        body = ("The Act Like Money automation keeps posting, but the AI label, first comment and Reel "
                "publishing need a working Meta token.\n\n" + "\n".join(f"- {p}" for p in problems) +
                "\n\n**Fix (2 minutes):** Graph API Explorer → your app → tick pages_show_list, "
                "pages_read_engagement, pages_manage_posts, pages_manage_engagement → Generate Access Token → "
                "approve for the Page → Access Token Debugger → Extend → paste into the META_PAGE_TOKEN secret. "
                "See docs/META_SETUP.md. This issue closes itself after the next healthy check.")
        if issue:
            _gh("PATCH", f"issues/{issue['number']}", json={"body": body})
        else:
            _gh("POST", "issues", json={"title": TITLE, "body": body})
    elif issue:
        _gh("PATCH", f"issues/{issue['number']}", json={"state": "closed"})
    s["data_access_until"] = _when(s.get("data_access_expires_at"))
    return s


def scheduled() -> list:
    """Upcoming posts Facebook itself is holding (Reels scheduled via the Graph API)."""
    try:
        b = meta_graph._get(f"{meta_graph.page_id()}/scheduled_posts", {"fields": "id,message,scheduled_publish_time", "limit": 25})
        return [{"id": x["id"], "at": x.get("scheduled_publish_time"), "text": (x.get("message") or "")[:60]} for x in b.get("data", [])]
    except Exception as exc:  # noqa: BLE001
        return [{"error": str(exc)[:200]}]



if __name__ == "__main__":
    res = check()
    print(json.dumps(res, indent=2))
    if os.environ.get("META_PAGE_TOKEN"):
        print("scheduled on Facebook:", json.dumps(scheduled(), indent=2))
        print("granted:", res.get("granted"))
        try:
            print("views: page 28d =", meta_graph.page_monthly_views(),
                  "| first post =", meta_graph.post_views("1548319211688701_122097466359590631"))
            print("view metric notes:", meta_graph.LAST_VIEW_ERRORS)
        except Exception as exc:  # noqa: BLE001
            print("views check failed:", str(exc)[:200])
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write(f"### Meta token\n- healthy: {not res.get('problems')}\n- data access until: {res.get('data_access_until')}\n"
                    + "".join(f"- ⚠ {p}\n" for p in res.get("problems", [])))
