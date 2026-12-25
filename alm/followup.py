"""Hourly follow-up: once each post is live, add the AI label and the first comment.

Runs from GitHub Actions every hour (`python -m alm.followup`). Needs META_PAGE_TOKEN;
without it, it exits quietly and the Quality Gate keeps listing the manual steps.
State: state/followups.json (one item per post; retried up to 6 times).
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import time

from . import STATE
from . import meta_graph

FILE = STATE / "followups.json"
GRACE_S = 10 * 60  # wait 10 min after the scheduled time so the post is surely live


def load() -> list[dict]:
    return json.loads(FILE.read_text()) if FILE.exists() else []


def save(items: list[dict]) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(items[-300:], indent=2))


def add(item: dict) -> None:
    items = load()
    items.append({"commented": False, "labelled": not item.get("label", True), "attempts": 0, **item})
    save(items)


def _buffer_links() -> dict:
    from .buffer_client import gql
    import os
    q = """query P($input: PostsInput!, $first: Int) { posts(first: $first, input: $input) {
      edges { node { id externalLink } } } }"""
    data = gql(q, {"first": 50, "input": {"organizationId": os.environ["BUFFER_ORG_ID"],
                                          "filter": {"status": "sent", "channelIds": [os.environ["BUFFER_CHANNEL_ID"]]}}})
    return {e["node"]["id"]: e["node"].get("externalLink") for e in data["posts"]["edges"]}


CANCEL = Path(__file__).resolve().parent.parent / "state" / "cancel.json"


def _cancel(log: list) -> None:
    """Remove duplicate scheduled posts listed in state/cancel.json (own mistakes only)."""
    if not CANCEL.exists():
        return
    left = []
    for oid in json.loads(CANCEL.read_text() or "[]"):
        try:
            meta_graph.delete(oid)
            log.append(f"cancelled duplicate {oid}")
        except Exception as exc:  # noqa: BLE001
            log.append(f"cancel {oid} failed: {str(exc)[:200]}")
            left.append(oid)
    CANCEL.write_text(json.dumps(left))


def run() -> dict:
    if not meta_graph.enabled():
        return {"skipped": "META_PAGE_TOKEN not set"}
    items, now, links, log = load(), time.time(), None, []
    _cancel(log)
    for it in items:
        if (it["commented"] and it["labelled"]) or it["attempts"] >= 6 or now < it.get("due_ts", 0) + GRACE_S:
            continue
        it["attempts"] += 1
        try:
            if not it.get("fb_object_id") and it.get("buffer_id"):
                links = links if links is not None else _buffer_links()
                link = links.get(it["buffer_id"])
                if not link:
                    log.append(f"{it['post_id']}: not published yet")
                    it["attempts"] -= 1
                    continue
                it["fb_object_id"] = link.rstrip("/").split("/")[-1]
            oid = meta_graph.full_id(it["fb_object_id"])
            errs = []
            if not it["labelled"]:
                try:
                    meta_graph.label_ai(oid)
                    it["labelled"] = True
                except Exception as exc:  # noqa: BLE001
                    errs.append(f"label: {str(exc)[:240]}")
            if not it["commented"] and it.get("comment"):
                try:
                    it["comment_id"] = meta_graph.comment(oid, it["comment"])
                    it["commented"] = True
                    it["pinned"] = meta_graph.pin_comment(it["comment_id"])
                except Exception as exc:  # noqa: BLE001
                    errs.append(f"comment: {str(exc)[:240]}")
            if errs:
                it["last_error"] = " | ".join(errs)
                log.append(f"{it['post_id']}: " + it["last_error"])
            if it.get("commented") and it.get("comment_id") and not it.get("pinned"):
                it["pinned"] = meta_graph.pin_comment(it["comment_id"])
            log.append(f"{it['post_id']}: labelled={it['labelled']} commented={it['commented']} pinned={it.get('pinned')}")
        except Exception as exc:  # noqa: BLE001
            it["last_error"] = str(exc)[:300]
            log.append(f"{it['post_id']}: error {it['last_error']}")
    save(items)
    return {"log": log}


if __name__ == "__main__":
    out = run()
    print(json.dumps(out, indent=2))
    sys.exit(0)
