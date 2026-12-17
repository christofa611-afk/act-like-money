"""One-off: move Reel drafts that were parked in Buffer onto Facebook directly.

Before the Meta token worked, Reels were saved as Buffer drafts so a person
could add the AI label. Now the Graph API can schedule them with the label on.
Reads state/migrate.json, downloads each draft's video, schedules it at the
original time with is_ai_generated=true, and registers the first comment.
The Buffer draft is left untouched (drafts never publish on their own).
"""
from __future__ import annotations

import json
import tempfile
from datetime import datetime, timezone

import requests

from . import STATE, followup, meta_graph
from .buffer_client import PUBLISHED, _read, _write, due_at

MIG = STATE / "migrate.json"
DISCLAIMER = "Educational example only, not financial advice."


def caption(p: dict) -> str:
    c = p["caption"]
    body = c["body"].rstrip()
    if c.get("discussion_prompt") and c["discussion_prompt"] not in body:
        body += "\n\n" + c["discussion_prompt"]
    if DISCLAIMER not in body:
        body += "\n\n" + DISCLAIMER
    return body + "\n\n" + " ".join(p["hashtags"])


def run() -> list:
    items, log = _read(MIG, []), []
    for it in items:
        if it.get("done"):
            continue
        p = json.loads((STATE / "payloads" / f"{it['post_id']}.json").read_text())
        ts = int(datetime.fromisoformat(due_at(p)).timestamp())
        if ts < datetime.now(timezone.utc).timestamp() + 15 * 60:
            log.append(f"{it['post_id']}: too late to schedule"); continue
        with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
            r = requests.get(it["video_url"], timeout=120); r.raise_for_status()
            f.write(r.content); f.flush()
            res = meta_graph.schedule_reel(f.name, caption(p), ts, ai_generated=True)
        oid = res.get("post_id") or res["video_id"]
        fu = [x for x in followup.load() if x["post_id"] != it["post_id"]]
        followup.save(fu)
        followup.add({"post_id": it["post_id"], "fb_object_id": oid, "due_ts": ts,
                      "comment": (p.get("affiliate") or {}).get("pinned_comment"), "label": False})
        pub = [x for x in _read(PUBLISHED, []) if x["post_id"] != it["post_id"]]
        pub.append({"post_id": it["post_id"], "fb_object_id": oid, "status": "scheduled", "format": p["format"],
                    "category": p["pain_point"]["category"], "slot": p["slot"], "hook": p["hook"]["text_overlay"],
                    "dueAt": datetime.fromtimestamp(ts, timezone.utc).isoformat()})
        _write(PUBLISHED, pub)
        it["done"], it["fb_object_id"] = True, oid
        log.append(f"{it['post_id']}: scheduled on Facebook with AI label, {res}")
    _write(MIG, items)
    return log


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
