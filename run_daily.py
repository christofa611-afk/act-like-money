"""Daily orchestrator: 1 Format A card + 1 Format B reel + 1 Format C reel, every day.

    python run_daily.py                       # full run for tomorrow
    python run_daily.py --dry-run             # everything except Buffer
    python run_daily.py --offline --stub --dry-run   # no keys/network: sample payloads, test footage + tone

Self-healing: LLM provider fallback + validator-driven rewrites + evergreen
fallback pool (prompt_engine), footage fallback queries (assemble_reel),
Buffer retry with backoff + persistent retry queue (buffer_client), heartbeat
file + non-zero exit so GitHub Actions emails you on failure.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from alm import ROOT, STATE
from alm import analytics, quality_gate, research
from alm.prompt_engine import generate

PAYLOADS = STATE / "payloads"


def heartbeat(stage: str, **kw):
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "heartbeat.json").write_text(json.dumps({"stage": stage, "ts": datetime.now(timezone.utc).isoformat(), **kw}, indent=2))


def render_and_queue(payload: dict, tmp: Path, dry: bool, stub: bool) -> dict:
    item = {"payload": payload}
    if payload["format"] == "A":
        from alm.render_card import render
        media = render(payload, str(tmp / f"{payload['post_id']}.png"))
    else:
        from alm.assemble_reel import assemble
        rep = assemble(payload, str(tmp / f"{payload['post_id']}.mp4"), stub=stub)
        media = rep["out"]
        item["footage"] = rep["segments"]
        item["ai_fallbacks"] = rep.get("ai_fallbacks", [])
        print(f"[{payload['format']}] visuals: " + ", ".join(sorted({sg.get('source', 'stock') for sg in rep['segments']}))
              + (f" | fallback: {rep['ai_fallbacks'][0]}" if rep.get("ai_fallbacks") else ""), flush=True)
    item["media"] = media
    if dry:
        item["queue"] = {"ok": False, "error": "dry run (not sent to Buffer)"}
    else:
        from alm import followup, meta_graph
        comment = (payload.get("affiliate") or {}).get("pinned_comment")
        if payload["format"] != "A" and meta_graph.enabled():
            # Reels go straight to Facebook via the official Graph API, scheduled, with the AI label
            from alm.buffer_client import due_at
            ts = int(datetime.fromisoformat(due_at(payload)).timestamp())
            text = payload["caption"]["body"].rstrip() + "\n\n" + " ".join(payload["hashtags"])
            try:
                res = meta_graph.schedule_reel(media, text, ts, ai_generated=True)  # every post is marked AI-made (owner request)
                item["queue"] = {"ok": True, "status": "scheduled on Facebook (AI label on)", **res}
                followup.add({"post_id": payload["post_id"], "fb_object_id": res.get("post_id") or res["video_id"],
                              "due_ts": ts, "comment": comment, "label": False})
                payload["compliance"]["publish_mode"] = "queue"
                from alm.buffer_client import PUBLISHED, _read, _write
                pub = _read(PUBLISHED, [])
                pub.append({"post_id": payload["post_id"], "fb_object_id": res.get("post_id") or res["video_id"],
                            "status": "scheduled", "format": payload["format"],
                            "category": payload["pain_point"]["category"], "slot": payload["slot"],
                            "hook": payload["hook"]["text_overlay"],
                            "dueAt": datetime.fromtimestamp(ts, timezone.utc).isoformat()})
                _write(PUBLISHED, pub[-1000:])
            except Exception as exc:  # noqa: BLE001 - fall back to a Buffer draft
                item["graph_error"] = str(exc)[:300]
                from alm.buffer_client import queue_post
                item["queue"] = queue_post(payload, media)
        else:
            from alm.buffer_client import queue_post, due_at
            item["queue"] = queue_post(payload, media)
            if item["queue"].get("ok"):
                followup.add({"post_id": payload["post_id"], "buffer_id": item["queue"]["buffer_id"],
                              "due_ts": int(datetime.fromisoformat(due_at(payload)).timestamp()),
                              "comment": comment, "label": True})
    return item


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=(date.today() + timedelta(days=1)).isoformat())
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--offline", action="store_true", help="use examples/sample_format_*.json instead of the LLM")
    ap.add_argument("--stub", action="store_true", help="test footage + tone instead of stock video + TTS")
    ap.add_argument("--out", default="out")
    a = ap.parse_args(argv)
    day = date.fromisoformat(a.date)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    PAYLOADS.mkdir(parents=True, exist_ok=True)

    heartbeat("analytics")
    opt = {} if a.offline else analytics.run()
    heartbeat("research")
    brief = "" if a.offline else research.brief()

    items, failures = [], []
    # retry queue first (posts that failed to queue on a previous run)
    retry_file = STATE / "retry_queue.json"
    retry = json.loads(retry_file.read_text()) if retry_file.exists() else []
    if retry and not a.dry_run:
        retry_file.unlink()
    with tempfile.TemporaryDirectory(prefix="alm_media_") as tmpd:  # deleted after upload
        tmp = Path(tmpd)
        for r in ([] if a.dry_run else retry):
            pf = PAYLOADS / f"{r['post_id']}.json"
            if pf.exists() and r.get("attempts", 1) < 4:
                heartbeat("retry", post=r["post_id"])
                it = render_and_queue(json.loads(pf.read_text()), tmp, a.dry_run, a.stub)
                if not it["queue"]["ok"]:
                    failures.append(r["post_id"])
                items.append(it)

        already = set()
        if not a.dry_run:  # idempotent: a backup or repeated run never double-posts a day
            pubf = STATE / "published.json"
            already = {p_["post_id"] for p_ in (json.loads(pubf.read_text()) if pubf.exists() else [])}
        for i, fmt in enumerate(("A", "B", "C")):
            if f"{day:%Y%m%d}-{fmt}" in already:
                print(f"[{fmt}] already queued for {day}, skipping", file=sys.stderr)
                continue
            if i and not a.offline:
                time.sleep(60)  # let Groq's free tokens-per-minute window reset between posts
            heartbeat("generate", format=fmt)
            offline = ROOT / "examples" / f"sample_format_{fmt.lower()}.json" if a.offline else None
            payload, log = generate(fmt, day, brief, offline, commit=not a.dry_run)
            print(f"[{fmt}] " + " | ".join(log), file=sys.stderr)
            if not payload:
                failures.append(f"{day}-{fmt}: no valid payload")
                continue
            (PAYLOADS / f"{payload['post_id']}.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False))
            (out / f"{payload['post_id']}.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False))
            heartbeat("render_queue", format=fmt)
            try:
                it = render_and_queue(payload, tmp, a.dry_run, a.stub)
            except Exception as exc:  # noqa: BLE001
                it = {"payload": payload, "queue": {"ok": False, "error": f"render failed: {exc}"[:400]}}
            if a.dry_run and it.get("media"):  # keep previews when testing
                dest = out / Path(it["media"]).name
                dest.write_bytes(Path(it["media"]).read_bytes())
                it["media"] = str(dest)
            if not it["queue"]["ok"] and not a.dry_run:
                failures.append(f"{payload['post_id']}: {it['queue']['error']}")
            items.append(it)

        heartbeat("quality_gate")
        md = quality_gate.build(items)
        if opt.get("page_seo_suggestion"):
            md += "\n\n## Page SEO suggestion (apply manually if you agree)\n" + json.dumps(opt["page_seo_suggestion"], indent=2)
        (out / "quality_gate.md").write_text(md, encoding="utf-8")
        quality_gate.send(md)

    heartbeat("done", failures=failures)
    if failures:
        print("FAILURES:\n" + "\n".join(failures), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
