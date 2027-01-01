"""Official Meta Graph API steps Buffer can't do: AI label + first comment.

Needs a long-lived Page access token (META_PAGE_TOKEN) with pages_show_list,
pages_read_engagement, pages_manage_posts and pages_manage_engagement, from a
free Meta developer app where you are an admin (no App Review needed for your
own Page). META_PAGE_ID defaults to the Act Like Money Page.

What it does (verified against Meta docs / v27 notes, Dec 2026):
- Reels: published straight to the Page via POST /{page-id}/video_reels
  (start -> rupload -> finish) with video_state=SCHEDULED,
  scheduled_publish_time and is_ai_generated=true, so they carry Meta's AI label.
- Photo/card posts (queued by Buffer): after they go live, POST /v27.0/{post-id}
  is_ai_generated=true (edit-only field added in Graph API v27).
- First comment: POST /{object-id}/comments as the Page with the affiliate copy.
- Pinning a comment has no public API, so that one step stays manual.
Posting a comment on your own post is official Page engagement, not
auto-commenting on other people's content.
"""
from __future__ import annotations

import os
from pathlib import Path

import requests

GRAPH = "https://graph.facebook.com"
VERSION = "v27.0"
DEFAULT_PAGE_ID = "1548319211688701"  # Act Like Money (from the first published post's URL)


class GraphError(RuntimeError):
    pass


def enabled() -> bool:
    return bool(os.environ.get("META_PAGE_TOKEN"))


_PAGE_TOKEN: str | None = None
_IS_PAGE = False


def _tok() -> str:
    """Return a Page access token.

    If the secret holds a user token (a common Graph Explorer mix-up), swap it
    for the Page's own token via GET /{page-id}?fields=access_token, which works
    when the user is an admin of the Page and granted pages_show_list.
    """
    global _PAGE_TOKEN
    if _PAGE_TOKEN:
        return _PAGE_TOKEN
    t = (os.environ.get("META_PAGE_TOKEN") or "").strip()
    if not t:
        raise GraphError("META_PAGE_TOKEN not set")
    _PAGE_TOKEN = t
    import hashlib
    print(f"meta_graph: secret fingerprint {hashlib.sha256(t.encode()).hexdigest()[:8]} (changes when the secret is replaced)")
    try:
        pr = requests.get(f"{GRAPH}/{VERSION}/me/permissions", params={"access_token": t}, timeout=30)
        if pr.ok:
            granted = sorted(x["permission"] for x in pr.json().get("data", []) if x.get("status") == "granted")
            need = {"pages_show_list", "pages_read_engagement", "pages_manage_posts", "pages_manage_engagement"}
            print(f"meta_graph: token permissions granted={granted} missing={sorted(need - set(granted))}")
    except Exception:  # noqa: BLE001
        pass
    try:
        r = requests.get(f"{GRAPH}/{VERSION}/{page_id()}", params={"fields": "access_token", "access_token": t}, timeout=30)
        pt = r.json().get("access_token") if r.ok else None
        if not pt:  # second route: the Pages this user manages
            acc = requests.get(f"{GRAPH}/{VERSION}/me/accounts", params={"fields": "id,name,access_token,tasks",
                                                                          "limit": 100, "access_token": t}, timeout=30).json()
            pages = acc.get("data", [])
            print("meta_graph: /me/accounts lists", [(p_.get("id"), p_.get("name"), p_.get("tasks")) for p_ in pages]
                  or acc.get("error", {}).get("message", "no pages"))
            pt = next((p_.get("access_token") for p_ in pages if p_.get("id") == page_id()), None)
        if pt:
            global _IS_PAGE
            _IS_PAGE = True
            if os.environ.get("GITHUB_ACTIONS"):
                print(f"::add-mask::{pt}", flush=True)  # keep the derived Page token out of public logs
            _PAGE_TOKEN = pt
            print("meta_graph: using Page access token")
        else:
            err = (r.json().get("error") or {}).get("message", "") if r.headers.get("content-type", "").startswith(("application/json", "text/javascript")) else ""
            print(f"meta_graph: could not fetch Page token ({r.status_code}) {err[:150]}")
        for label, tk in (("secret", t), ("page", _PAGE_TOKEN)):
            d = requests.get(f"{GRAPH}/{VERSION}/debug_token", params={"input_token": tk, "access_token": tk}, timeout=30).json().get("data", {})
            print(f"meta_graph: {label} token type={d.get('type')} expires_at={d.get('expires_at')} "
                  f"data_access_expires_at={d.get('data_access_expires_at')} (0 = never)")
    except Exception as exc:  # noqa: BLE001
        print(f"meta_graph: Page token lookup failed: {exc}")
    return _PAGE_TOKEN


def page_id() -> str:
    return os.environ.get("META_PAGE_ID") or DEFAULT_PAGE_ID


def full_id(object_id: str) -> str:
    """Graph needs '{page-id}_{post-id}' for Page posts; a bare id hits the retired 'statuses' API (#12)."""
    oid = str(object_id)
    return oid if "_" in oid else f"{page_id()}_{oid}"


def _post(path: str, data: dict, timeout: int = 60) -> dict:
    r = requests.post(f"{GRAPH}/{VERSION}/{path}", data={**data, "access_token": _tok()}, timeout=timeout)
    body = r.json() if r.headers.get("content-type", "").startswith(("application/json", "text/javascript")) else {}
    if r.status_code >= 400 or "error" in body:
        raise GraphError(f"{path}: HTTP {r.status_code} {str(body.get('error', r.text))[:300]}")
    return body


def schedule_reel(video_path: str, description: str, publish_ts: int, ai_generated: bool = True) -> dict:
    """Upload + schedule a Reel with the AI label. Returns {'video_id', 'post_id'?}."""
    pid = page_id()
    start = _post(f"{pid}/video_reels", {"upload_phase": "start"})
    vid = start["video_id"]
    size = Path(video_path).stat().st_size
    with open(video_path, "rb") as fh:
        up = requests.post(f"https://rupload.facebook.com/video-upload/{VERSION}/{vid}", data=fh, timeout=900,
                           headers={"Authorization": f"OAuth {_tok()}", "offset": "0", "file_size": str(size),
                                    "Content-Type": "application/octet-stream"})
    if up.status_code >= 400 or not up.json().get("success"):
        raise GraphError(f"reel upload failed: {up.status_code} {up.text[:300]}")
    fin = _post(f"{pid}/video_reels", {
        "upload_phase": "finish", "video_id": vid, "video_state": "SCHEDULED",
        "scheduled_publish_time": str(publish_ts), "description": description,
        "is_ai_generated": "true" if ai_generated else "false"})
    return {"video_id": vid, "post_id": fin.get("post_id")}


def label_ai(post_id: str) -> dict:
    """Edit a live Page post so it carries Meta's AI label (Graph v27+)."""
    return _post(post_id, {"is_ai_generated": "true"})


def comment(object_id: str, message: str) -> str:
    """Post the first comment as the Page. Returns the comment id."""
    return _post(f"{object_id}/comments", {"message": message})["id"]



def _get(path: str, params: dict, timeout: int = 30) -> dict:
    r = requests.get(f"{GRAPH}/{VERSION}/{path}", params={**params, "access_token": _tok()}, timeout=timeout)
    body = r.json() if r.headers.get("content-type", "").startswith(("application/json", "text/javascript")) else {}
    if r.status_code >= 400 or "error" in body:
        raise GraphError(f"{path}: HTTP {r.status_code} {str(body.get('error', ''))[:200]}")
    return body


def post_engagement(object_id: str) -> dict:
    """Reactions, comments and shares on one of our own Page posts (pages_read_engagement)."""
    b = _get(object_id, {"fields": "reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0),shares"})
    return {"reactions": (b.get("reactions") or {}).get("summary", {}).get("total_count", 0),
            "comments": (b.get("comments") or {}).get("summary", {}).get("total_count", 0),
            "shares": (b.get("shares") or {}).get("count", 0)}


NEEDED_PERMISSIONS = {"pages_show_list", "pages_read_engagement", "pages_manage_posts", "pages_manage_engagement"}


def token_status() -> dict:
    """Health of the Meta token: validity, permissions, expiry. Never returns the token itself."""
    t = (os.environ.get("META_PAGE_TOKEN") or "").strip()
    if not t:
        return {"ok": False, "problem": "META_PAGE_TOKEN secret is empty"}
    d = requests.get(f"{GRAPH}/{VERSION}/debug_token", params={"input_token": t, "access_token": t}, timeout=30).json().get("data", {})
    granted = set(d.get("scopes") or [])
    out = {"valid": bool(d.get("is_valid")), "type": d.get("type"), "expires_at": d.get("expires_at"),
           "data_access_expires_at": d.get("data_access_expires_at"), "missing": sorted(NEEDED_PERMISSIONS - granted),
           "granted": sorted(granted), "app": d.get("application"), "app_id": d.get("app_id")}
    out["ok"] = out["valid"] and not out["missing"]
    return out


def delete(object_id: str) -> bool:
    r = requests.delete(f"{GRAPH}/{VERSION}/{object_id}", params={"access_token": _tok()}, timeout=30)
    body = r.json() if r.content else {}
    if r.status_code >= 400 or "error" in body:
        raise GraphError(f"delete {object_id}: HTTP {r.status_code} {str(body.get('error', ''))[:200]}")
    return True


def post_views(object_id: str) -> int:
    """Unique views/reach of one of our posts. Needs read_insights; returns 0 without it."""
    for metric_path, metric in ((f"{object_id}/insights", "post_total_media_view_unique"),
                                (f"{object_id}/insights", "post_total_media_views_unique"),
                                (f"{object_id}/insights", "post_media_view"),
                                (f"{object_id}/insights", "post_impressions_unique"),
                                (f"{object_id.split('_')[-1]}/video_insights", "blue_reels_play_count"),
                                (f"{object_id.split('_')[-1]}/video_insights", "post_impressions_unique")):
        try:
            b = _get(metric_path, {"metric": metric})
            for row in b.get("data", []):
                vals = row.get("values") or [{}]
                v = vals[-1].get("value")
                if isinstance(v, (int, float)) and v > 0:
                    return int(v)
        except GraphError:
            continue
    return 0


LAST_VIEW_ERRORS: list = []


def page_monthly_views() -> int:
    """Page-level unique reach over the last 28 days (read_insights), 0 if unavailable."""
    # Meta replaced impressions with "views" metrics (live 15 Jun 2026); older names kept as fallbacks
    for metric in ("page_total_media_view_unique", "page_media_view", "page_impressions_unique"):
        try:
            b = _get(f"{page_id()}/insights", {"metric": metric, "period": "days_28"})
            for row in b.get("data", []):
                v = (row.get("values") or [{}])[-1].get("value")
                if isinstance(v, (int, float)):
                    return int(v)
            LAST_VIEW_ERRORS.append(f"{metric}: no data")
        except GraphError as exc:
            LAST_VIEW_ERRORS.append(f"{metric}: {str(exc)[-120:]}")
            continue
    return 0


def pin_comment(comment_id: str) -> bool:
    """Ask Meta to pin our own comment. Graph accepts is_pinned on comments (success:true);
    pinning is best-effort because it is not in Meta's public comment docs."""
    try:
        return bool(_post(comment_id, {"is_pinned": "true"}).get("success"))
    except GraphError:
        return False


def has_page_token() -> bool:
    """True when we hold the Act Like Money Page's own token (needed to post Reels and comments)."""
    if not enabled():
        return False
    _tok()
    return _IS_PAGE


# ------------------------------------------------------------------ numbers for the 14-day tests
def _last_value(path: str, metric: str, params: dict | None = None):
    """Latest value of one insight, or None when Facebook doesn't return it (0 is a real answer)."""
    try:
        for row in _get(path, {"metric": metric, **(params or {})}).get("data", []):
            v = (row.get("values") or [{}])[-1].get("value")
            if isinstance(v, (int, float)):
                return v
        LAST_VIEW_ERRORS.append(f"{metric}: no data")
    except GraphError as exc:
        LAST_VIEW_ERRORS.append(f"{metric}: {str(exc)[-160:]}")
    return None


def post_viewers(object_id: str) -> int | None:
    """People who saw one post."""
    for metric in ("post_total_media_view_unique", "post_impressions_unique"):
        v = _last_value(f"{object_id}/insights", metric)
        if v is not None:
            return int(v)
    return None


def reel_average_seconds(object_id: str) -> float | None:
    """Average seconds watched for one of our Reels."""
    ids = [object_id.split("_")[-1]]
    try:
        b = _get(object_id, {"fields": "attachments{target{id},media_type}"})
        ids = [a["target"]["id"] for a in (b.get("attachments") or {}).get("data", []) if (a.get("target") or {}).get("id")] + ids
    except GraphError as exc:
        LAST_VIEW_ERRORS.append(f"attachments: {str(exc)[-160:]}")
    for path in [f"{i}/video_insights" for i in ids] + [f"{object_id}/insights"]:
        v = _last_value(path, "post_video_avg_time_watched")
        if v is not None:
            return round(v / 1000, 1)  # Facebook reports milliseconds
    return None


def daily_follows(first, last) -> dict:
    """New Page follows per day, as {ISO date: count}."""
    from datetime import date, timedelta
    last = min(last, date.today())
    for metric in ("page_daily_follows_unique", "page_daily_follows"):
        try:
            b = _get(f"{page_id()}/insights", {"metric": metric, "period": "day", "since": first.isoformat(),
                                               "until": (last + timedelta(days=1)).isoformat()})
        except GraphError as exc:
            LAST_VIEW_ERRORS.append(f"{metric}: {str(exc)[-160:]}")
            continue
        out = {}
        for row in b.get("data", []):
            for v in row.get("values", []):
                # end_time is the midnight that closes the day
                d = date.fromisoformat(v["end_time"][:10]) - timedelta(days=1)
                out[d.isoformat()] = int(v.get("value") or 0)
        if out:
            return out
        LAST_VIEW_ERRORS.append(f"{metric}: no data")
    return {}
