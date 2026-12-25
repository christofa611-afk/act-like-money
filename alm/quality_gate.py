"""Pre-Publish Human Quality Gate: one daily summary of the 3 queued posts.

Lists, per post: format, slot, hook, pain -> solution, render checks (resolution,
duration, loudness), footage sources, AI-label status and the exact action
needed in Meta Business Suite, the pinned comment to paste + pin, and all
compliance check results. Written to out/quality_gate.md and (optionally)
POSTed to ALERT_WEBHOOK_URL (Discord/Slack/ntfy-style incoming webhook).
"""
from __future__ import annotations

import json
import os
import subprocess

import requests


def media_facts(path: str) -> dict:
    try:
        p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height",
                            "-show_entries", "format=duration", "-of", "json", path], capture_output=True, text=True)
        d = json.loads(p.stdout)
        v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
        return {"res": f"{v.get('width')}x{v.get('height')}", "duration": round(float(d.get("format", {}).get("duration", 0)), 1)}
    except Exception:  # noqa: BLE001
        return {}


def loudness(path: str) -> str:
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True)
    tail = p.stderr[p.stderr.rfind("Summary:"):]
    i = next((ln.split(":")[1].strip() for ln in tail.splitlines() if ln.strip().startswith("I:")), "?")
    return i


def build(items: list[dict]) -> str:
    lines = ["# Act Like Money: Pre-Publish Quality Gate", ""]
    needs = []
    for it in items:
        p, media, res = it["payload"], it.get("media"), it.get("queue", {})
        c = p["compliance"]
        facts = media_facts(media) if media else {}
        lines += [f"## Format {p['format']} ({p['slot']}, {p['publish_date']})  {p['post_id']}",
                  f"- Hook: {p['hook']['text_overlay']}",
                  f"- Pain: {p['pain_point']['statement']}",
                  f"- Fix: {p['solution']['summary']}",
                  f"- Media: {facts.get('res', '?')}" + (f", {facts.get('duration')}s" if p['format'] != 'A' else "")
                  + (f", loudness {loudness(media)}" if media and p['format'] != 'A' else ""),
                  f"- Footage: {', '.join((s.get('clip') or s.get('source', 'ai')) + (' (' + s['res'] + ')' if s.get('res') else '') for s in it.get('footage', [])) or ('n/a (typography card)' if p['format'] == 'A' else 'none recorded (stub/test run)')}",
                  f"- Buffer: {'queued ' + res.get('status', '') if res.get('ok') else 'NOT QUEUED: ' + str(res.get('error'))}",
                  f"- AI label: {'REQUIRED: ' + c['ai_label_reason'] if c['ai_label_required'] else 'not required (' + c['ai_label_reason'] + ')'}",
                  f"- Compliance: {sum(ch['pass'] for ch in c['checks'])}/{len(c['checks'])} checks passed"
                  + (f"; warnings: {p.get('_warnings')}" if p.get('_warnings') else ""),
                  f"- Source: {p.get('_source', 'LLM')}",
                  "- Pinned comment (paste as first comment, then Pin):", "", "```", (p.get('affiliate') or {}).get('pinned_comment', '(none)'), "```", ""]
        auto = bool(__import__("os").environ.get("META_PAGE_TOKEN"))
        if c["ai_label_required"] and not auto:
            needs.append(f"{p['post_id']}: open the Buffer draft, schedule it, and after it publishes turn on "
                         "'AI info' / 'Add AI label' on the Reel in Meta Business Suite.")
        needs.append(f"{p['post_id']}: after publishing, " + ("pin the first comment (posted automatically)."
                     if auto else "add the pinned comment above and pin it."))
    lines += ["## Your checklist today", *[f"- [ ] {n}" for n in needs],
              "- [ ] Watch each Reel once: footage sharp, no distorted faces/hands, narration clear and warm."]
    return "\n".join(lines)


def send(markdown: str) -> None:
    url = os.environ.get("ALERT_WEBHOOK_URL")
    if not url:
        return
    try:
        requests.post(url, json={"content": markdown[:1900], "text": markdown[:3900]}, timeout=20)
    except Exception:  # noqa: BLE001
        pass
