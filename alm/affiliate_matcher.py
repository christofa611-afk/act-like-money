"""Automated affiliate link matcher for the 6 Selar products.

Scores every product against the post's pain category + text, applies a
rotation cooldown so the same link isn't hammered, and writes the exact
pinned-comment copy. Links only ever go in the pinned comment, never the caption.

Usage:
    python -m alm.affiliate_matcher examples/sample_format_a.json
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import date
from pathlib import Path

from . import CONFIG, STATE, load_json

TEXT_WEIGHT = 0.25
_SESSION: list[dict] = []  # picks made in this process (keeps rotation working in dry runs)  # keyword overlap adds up to +0.25 on top of the category weight


def _post_text(payload: dict) -> str:
    parts = [
        payload["pain_point"]["statement"],
        payload["pain_point"]["real_world_scenario"],
        payload["solution"]["summary"],
        " ".join(s["action"] + " " + s["detail"] for s in payload["solution"]["steps"]),
        payload["caption"]["body"],
    ]
    return " ".join(parts).lower()


def score_products(payload: dict, catalog: dict) -> list[tuple[float, dict]]:
    category = payload["pain_point"]["category"]
    text = _post_text(payload)
    scored = []
    for p in catalog["products"]:
        base = p["pain_weights"].get(category, 0.0)
        hits = sum(1 for kw in p["keywords"] if re.search(r"\b" + re.escape(kw.lower()) + r"\b", text))
        kw_bonus = TEXT_WEIGHT * min(hits, 3) / 3
        scored.append((round(base + kw_bonus, 3), p))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored


def _load_history(path: Path) -> list[dict]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return []


def _save_history(path: Path, history: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(history[-200:], indent=2), encoding="utf-8")


def match(payload: dict, catalog: dict | None = None, history_path: Path | None = None,
          commit: bool = True) -> tuple[dict, str | None]:
    """Return (affiliate object, caption callout) for the payload (and record it in rotation history)."""
    catalog = catalog or load_json(CONFIG / "affiliates.json")
    rot = catalog["rotation"]
    history_path = history_path or (STATE / Path(rot["history_file"]).name)
    history = _load_history(history_path) + _SESSION

    recent_ids = [h["product_id"] for h in history[-rot["cooldown_posts"]:]]
    today = payload.get("publish_date") or date.today().isoformat()
    used_today = [h["product_id"] for h in history if h.get("date") == today]

    ranked = score_products(payload, catalog)
    chosen_score, chosen = None, None
    for s, p in ranked:
        if s <= 0:
            continue
        if used_today.count(p["id"]) >= rot["max_same_product_per_day"]:
            continue
        if p["id"] in recent_ids and s < 1.0:  # a perfect fit may break cooldown
            continue
        chosen_score, chosen = s, p
        break
    if chosen is None:  # cooldown too strict: best product not yet used today, else best overall
        chosen_score, chosen = next(((s, p) for s, p in ranked
                                     if s > 0 and used_today.count(p["id"]) < rot["max_same_product_per_day"]),
                                    ranked[0])

    match_type = "direct" if chosen_score >= catalog["min_direct_score"] else "bridge"
    templates = catalog["direct_templates"] if match_type == "direct" else catalog["bridge_templates"]
    # deterministic template pick so reruns are idempotent
    seed = int(hashlib.sha256(f"{today}{payload['format']}".encode()).hexdigest(), 16)
    comment = templates[seed % len(templates)].format(blurb=chosen["comment_blurb"], url=chosen["url"])
    comment = comment[0].upper() + comment[1:]

    result = {
        "product_id": chosen["id"],
        "url": chosen["url"],
        "match_type": match_type,
        "score": chosen_score,
        "pinned_comment": comment,
    }
    callout = catalog.get("caption_callouts", {}).get(match_type)
    pick = {"date": today, "format": payload["format"], "product_id": chosen["id"]}
    _SESSION.append(pick)
    if commit:
        saved = _load_history(history_path) + [pick]
        _save_history(history_path, saved)
    return result, callout


def apply(payload: dict, catalog: dict | None = None, commit: bool = True) -> dict:
    """Match, stage the pinned comment, and make the caption callout honest for the match type."""
    aff, callout = match(payload, catalog, commit=commit)
    payload["affiliate"] = aff
    if callout:
        old = payload["caption"]["first_comment_callout"]
        body = payload["caption"]["body"]
        payload["caption"]["body"] = body.replace(old, callout) if old in body else body.rstrip() + "\n\n" + callout
        payload["caption"]["first_comment_callout"] = callout
    return payload


if __name__ == "__main__":
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = apply(data, commit=False)
    print(json.dumps({"affiliate": out["affiliate"], "caption_callout": out["caption"]["first_comment_callout"]}, indent=2))
