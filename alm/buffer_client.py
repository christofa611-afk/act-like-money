"""Official Buffer API client (GraphQL at https://api.buffer.com, uploads at uploads.buffer.com).

Verified against developers.buffer.com (Dec 2026):
- Auth: `Authorization: Bearer <BUFFER_API_KEY>`.
- Media must be uploaded to Buffer first; attach by asset id.
  Single-request tus upload: POST https://uploads.buffer.com/uploads with
  Tus-Resumable 1.0.0, Upload-Length, Upload-Metadata (filename, organizationId; base64) -> 201 + asset JSON.
- createPost input: channelId, text, schedulingType (automatic|notification), mode
  (addToQueue|shareNow|shareNext|customScheduled), dueAt, saveToDraft, assets[{image|video:{id}}],
  metadata.facebook.{type: post|reel|story, firstComment}.
- Facebook metadata has NO AI-label field -> AI-labelled Reels are saved as drafts + alert.
- firstComment is a paid-plan feature (not on Free).
- Free plan API limits: 150 req / 15 min, 600 / 24 h, 1,000 / channel / month; 10 queued posts per channel.
"""
from __future__ import annotations

import base64
import json
import os
import time
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from . import STATE, settings

API = "https://api.buffer.com"
UPLOAD = "https://uploads.buffer.com/uploads"
RETRY_QUEUE = STATE / "retry_queue.json"
PUBLISHED = STATE / "published.json"

CREATE_POST = """
mutation CreatePost($input: CreatePostInput!) {
  createPost(input: $input) {
    __typename
    ... on PostActionSuccess { post { id status dueAt } }
    ... on MutationError { message }
  }
}"""

POSTS_WITH_METRICS = """
query Posts($input: PostsInput!, $first: Int, $after: String) {
  posts(first: $first, after: $after, input: $input) {
    edges { node { id text dueAt channelId metrics { type name value unit } metricsUpdatedAt } }
    pageInfo { endCursor hasNextPage }
  }
}"""


class BufferError(RuntimeError):
    pass


def _key() -> str:
    k = os.environ.get("BUFFER_API_KEY")
    if not k:
        raise BufferError("BUFFER_API_KEY not set")
    return k


def gql(query: str, variables: dict, retries: int = 4) -> dict:
    for attempt in range(retries):
        r = requests.post(API, json={"query": query, "variables": variables}, timeout=60,
                          headers={"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"})
        if r.status_code in (429, 502, 503, 504):
            time.sleep(min(60, 5 * 2 ** attempt))
            continue
        r.raise_for_status()
        body = r.json()
        if body.get("errors"):
            raise BufferError(json.dumps(body["errors"])[:800])
        return body["data"]
    raise BufferError(f"Buffer API unavailable after {retries} attempts")


def upload_file(path: str, org_id: str) -> str:
    """Upload a local render (<=100 MB) in one tus request; returns the asset id."""
    size = Path(path).stat().st_size
    if size > 100 * 1024 * 1024:
        raise BufferError("file > 100 MB: use a chunked tus client")
    meta = ",".join(f"{k} {base64.b64encode(v.encode()).decode()}" for k, v in
                    {"filename": Path(path).name, "organizationId": org_id}.items())
    for attempt in range(4):
        with open(path, "rb") as fh:
            r = requests.post(UPLOAD, data=fh, timeout=600, headers={
                "Authorization": f"Bearer {_key()}", "Tus-Resumable": "1.0.0",
                "Content-Type": "application/offset+octet-stream",
                "Upload-Length": str(size), "Upload-Metadata": meta})
        if r.status_code in (200, 201):
            return r.json()["id"]
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(10 * (attempt + 1))
            continue
        raise BufferError(f"upload failed {r.status_code}: {r.text[:300]}")
    raise BufferError("upload failed after retries")


def due_at(payload: dict) -> str:
    """Go-live time: the country's own local hour (region_times), or the default slot time."""
    cfg = settings()
    fmt = payload["format"]
    region = ((payload.get("pain_point") or {}).get("region_focus") or [None])[0]
    local = cfg.get("region_times", {}).get(region)
    zone, clock = (local["timezone"], local[fmt]) if local else (cfg["timezone"], cfg["daily_slots"][fmt]["local_time"])
    hh, mm = map(int, clock.split(":"))
    d = date.fromisoformat(payload["publish_date"])
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=ZoneInfo(zone)).isoformat()


def build_input(payload: dict, asset_id: str, channel_id: str) -> dict:
    cfg = settings()
    fmt = payload["format"]
    text = payload["caption"]["body"].rstrip() + "\n\n" + " ".join(payload["hashtags"])
    asset = ({"image": {"id": asset_id, "metadata": {"altText": payload["seo"]["alt_text"]}}}
             if fmt == "A" else {"video": {"id": asset_id, "metadata": {"thumbnailOffset": 1500}}})
    fb = {"type": "post" if fmt == "A" else "reel"}
    if cfg["publishing"]["buffer_first_comment_supported"] and payload.get("affiliate"):
        fb["firstComment"] = payload["affiliate"]["pinned_comment"]
    inp = {
        "channelId": channel_id,
        "text": text,
        "schedulingType": "automatic",
        "mode": "customScheduled",
        "dueAt": due_at(payload),
        "assets": [asset],
        "metadata": {"facebook": fb},
    }
    if payload["compliance"]["publish_mode"] == "draft_for_ai_label":
        # Buffer can't set Meta's AI label: keep as a draft so a human schedules it
        # and toggles "AI info" in Meta Business Suite (see docs/COMPLIANCE.md).
        inp["saveToDraft"] = True
    return inp


def _read(p: Path, default):
    return json.loads(p.read_text()) if p.exists() else default


def _write(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2))


def queue_post(payload: dict, media_path: str) -> dict:
    """Upload + create. On failure the job goes to the retry queue (self-healing)."""
    org, chan = os.environ.get("BUFFER_ORG_ID"), os.environ.get("BUFFER_CHANNEL_ID")
    try:
        if not (org and chan):
            raise BufferError("BUFFER_ORG_ID / BUFFER_CHANNEL_ID not set")
        asset = upload_file(media_path, org)
        res = gql(CREATE_POST, {"input": build_input(payload, asset, chan)})["createPost"]
        if res["__typename"] != "PostActionSuccess":
            raise BufferError(res.get("message", res["__typename"]))
        post = res["post"]
        pub = _read(PUBLISHED, [])
        pub.append({"post_id": payload["post_id"], "buffer_id": post["id"], "status": post["status"],
                    "format": payload["format"], "category": payload["pain_point"]["category"],
                    "slot": payload["slot"], "hook": payload["hook"]["text_overlay"], "dueAt": post["dueAt"]})
        _write(PUBLISHED, pub[-1000:])
        return {"ok": True, "buffer_id": post["id"], "status": post["status"]}
    except Exception as exc:  # noqa: BLE001
        q = _read(RETRY_QUEUE, [])
        q.append({"post_id": payload["post_id"], "media": media_path, "error": str(exc)[:500],
                  "attempts": 1, "ts": datetime.now(timezone.utc).isoformat()})
        _write(RETRY_QUEUE, q)
        return {"ok": False, "error": str(exc)[:500]}


def fetch_metrics(days: int = 14) -> list[dict]:
    org, chan = os.environ["BUFFER_ORG_ID"], os.environ["BUFFER_CHANNEL_ID"]
    out, after = [], None
    while True:
        data = gql(POSTS_WITH_METRICS, {"first": 50, "after": after, "input": {
            "organizationId": org, "filter": {"status": "sent", "channelIds": [chan]}}})["posts"]
        out += [e["node"] for e in data["edges"]]
        if not data["pageInfo"]["hasNextPage"] or len(out) >= 200:
            return out
        after = data["pageInfo"]["endCursor"]
