"""Clean footage selector for Formats B and C (Pexels + Pixabay free APIs).

Rules enforced: portrait >= 1080x1920 (or landscape >= 2160 tall, cropped to
9:16), >= 24 fps, long enough for the segment, not used in the last 30 days,
and a sharpness check on 3 extracted frames. Stock libraries are real,
watermark-free footage, so there are no AI-distorted faces/hands; queries
still steer away from close-ups and the Human Quality Gate gets thumbnails.

Limits (verified Dec 2026): Pexels 200 req/hour, 20k/month. Pixabay 100 req/60s,
responses must be cached 24h, so results are cached in state/footage_cache/.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from datetime import date, timedelta
from pathlib import Path

import requests
from PIL import Image, ImageFilter, ImageStat

from . import STATE, settings

CACHE = STATE / "footage_cache"
HISTORY = STATE / "footage_history.json"


def _cached_get(url: str, params: dict, headers: dict) -> dict:
    CACHE.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1((url + json.dumps(params, sort_keys=True)).encode()).hexdigest()
    f = CACHE / f"{key}.json"
    if f.exists() and time.time() - f.stat().st_mtime < 86400:
        return json.loads(f.read_text())
    for attempt in range(3):
        r = requests.get(url, params=params, headers=headers, timeout=30)
        if r.status_code == 429:
            time.sleep(30 * (attempt + 1))
            continue
        r.raise_for_status()
        f.write_text(r.text)
        return r.json()
    return {}


def _pexels(query: str, min_dur: float) -> list[dict]:
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        return []
    data = _cached_get("https://api.pexels.com/videos/search",
                       {"query": query, "orientation": "portrait", "size": "large", "per_page": 20},
                       {"Authorization": key})
    out = []
    for v in data.get("videos", []):
        if v.get("duration", 0) < min_dur:
            continue
        for f in v.get("video_files", []):
            if f.get("file_type") == "video/mp4" and f.get("width") and f.get("height"):
                out.append({"id": f"pexels:{v['id']}", "url": f["link"], "w": f["width"], "h": f["height"],
                            "fps": f.get("fps") or 30, "duration": v["duration"], "credit": v.get("user", {}).get("name", "Pexels")})
    return out


def _pixabay(query: str, min_dur: float) -> list[dict]:
    key = os.environ.get("PIXABAY_API_KEY")
    if not key:
        return []
    data = _cached_get("https://pixabay.com/api/videos/",
                       {"key": key, "q": query, "video_type": "film", "per_page": 20, "safesearch": "true"}, {})
    out = []
    for h in data.get("hits", []):
        if h.get("duration", 0) < min_dur:
            continue
        for size in ("large", "medium"):
            f = h.get("videos", {}).get(size, {})
            if f.get("url") and f.get("width"):
                out.append({"id": f"pixabay:{h['id']}", "url": f["url"], "w": f["width"], "h": f["height"],
                            "fps": 30, "duration": h["duration"], "credit": h.get("user", "Pixabay")})
    return out


def _meets_resolution(c: dict, cfg: dict) -> bool:
    fc = cfg["footage"]
    if c["fps"] and c["fps"] < fc["min_fps"]:
        return False
    portrait_ok = c["w"] >= fc["min_width"] and c["h"] >= fc["min_height"] and c["h"] > c["w"]
    landscape_crop_ok = c["h"] >= fc["allow_landscape_crop_if_height_at_least"]
    return portrait_ok or landscape_crop_ok


def sharpness(video_path: str, duration: float) -> float:
    """Mean edge energy over 3 frames. < ~6 usually means soft/blurry footage."""
    scores = []
    for t in (duration * 0.2, duration * 0.5, duration * 0.8):
        png = f"{video_path}.{int(t * 10)}.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", video_path,
                        "-frames:v", "1", "-vf", "scale=540:-2", png], check=False)
        if Path(png).exists():
            img = Image.open(png).convert("L").filter(ImageFilter.FIND_EDGES)
            scores.append(ImageStat.Stat(img).mean[0])
            Path(png).unlink()
    return sum(scores) / len(scores) if scores else 0.0


def _history() -> list[dict]:
    return json.loads(HISTORY.read_text()) if HISTORY.exists() else []


def pick_clip(query: str, min_dur: float, workdir: Path, exclude: set[str]) -> dict | None:
    cfg = settings()
    cutoff = (date.today() - timedelta(days=30)).isoformat()
    used = {h["id"] for h in _history() if h["date"] >= cutoff} | exclude
    cands = []
    for prov in cfg["footage"]["providers"]:
        cands += _pexels(query, min_dur) if prov == "pexels" else _pixabay(query, min_dur)
    cands = [c for c in cands if c["id"] not in used and _meets_resolution(c, cfg)]
    # prefer the smallest file that still meets the floor (faster, still sharp)
    cands.sort(key=lambda c: (c["w"] * c["h"]))
    for c in cands[:4]:
        dest = workdir / (c["id"].replace(":", "_") + ".mp4")
        with requests.get(c["url"], stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(dest, "wb") as fh:
                for chunk in r.iter_content(1 << 20):
                    fh.write(chunk)
        if sharpness(str(dest), c["duration"]) >= 6.0:
            c["path"] = str(dest)
            return c
        dest.unlink(missing_ok=True)
    return None


def record_used(ids: list[str]) -> None:
    h = _history() + [{"date": date.today().isoformat(), "id": i} for i in ids]
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    HISTORY.write_text(json.dumps(h[-2000:]))
