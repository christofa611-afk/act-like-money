"""Formats B & C: narration + footage + kinetic captions -> 1080x1920 MP4.

Pipeline per segment: Edge-TTS (word timings) -> clip trimmed to the spoken
length (zero dead air) -> scale/crop 9:16 -> concat. Then: word-by-word
kinetic captions + overlay/pill text burned in (ASS via libass), voice
normalised to -14 LUFS / -1 dBTP, optional royalty-free bed 24 dB under the
voice with sidechain ducking. All temp files live in a TemporaryDirectory
that is deleted when the run ends (zero local storage).

Usage:
    python -m alm.assemble_reel examples/sample_format_c.json out/reel_c.mp4
    python -m alm.assemble_reel examples/sample_format_c.json out/test.mp4 --stub   # no network: test pattern + tone
"""
from __future__ import annotations

import asyncio
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

from . import ROOT, settings

W, H = 1080, 1920
BREATH_S = 0.12  # natural breath between segments, not dead air
GENERIC_QUERIES = ["city street evening", "morning coffee table", "notebook desk window", "kitchen counter morning",
                   "walking sidewalk sunset", "grocery store aisle"]


def run(cmd: list[str]):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"command failed: {' '.join(cmd[:6])}...\n{p.stderr[-1500:]}")
    return p


def probe_duration(path: str) -> float:
    p = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path])
    return float(p.stdout.strip())


# ------------------------------------------------------------------ TTS
async def _edge_tts(text: str, voice: str, speed: float, out_mp3: str) -> list[dict]:
    import edge_tts  # pip install edge-tts (7.x: boundary param, default is SentenceBoundary)
    rate = f"{round((speed - 1) * 100):+d}%"
    comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    words = []
    with open(out_mp3, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                words.append({"start": chunk["offset"] / 1e7, "end": (chunk["offset"] + chunk["duration"]) / 1e7,
                              "word": chunk["text"]})
    return words


def tts_segment(text: str, voice: str, speed: float, out: str, stub: bool) -> list[dict]:
    if stub:  # offline test: tone with evenly spaced fake word timings
        words = text.split()
        dur = max(1.0, len(words) / 2.8)
        run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=220:duration={dur}",
             "-ar", "24000", out])
        step = dur / len(words)
        return [{"start": i * step, "end": (i + 1) * step, "word": w} for i, w in enumerate(words)]
    # Edge TTS sometimes drops the connection (close code 1006) when many reels are voiced in a row:
    # retry with backoff, then fall back to the other configured voices.
    import time as _t
    voices = [voice] + [v for v in settings()["voice"]["voices"] if v != voice]
    last = None
    for v in voices[:3]:
        for wait in (0, 5, 15, 40):
            if wait:
                _t.sleep(wait)
            try:
                words = asyncio.run(_edge_tts(text, v, speed, out))
                if words and Path(out).stat().st_size > 1000:
                    return words
                last = RuntimeError("empty TTS audio")
            except Exception as exc:  # noqa: BLE001
                last = exc
    raise RuntimeError(f"TTS failed after retries: {last}")


# ------------------------------------------------------------------ captions (ASS)
def _ass_time(t: float) -> str:
    h, rem = divmod(max(t, 0), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _esc(t: str) -> str:
    return t.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def build_ass(payload: dict, timeline: list[dict], total: float, font: str) -> str:
    fmt = payload["format"]
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Kinetic,{font},84,&H00FFFFFF,&H0041B0F5,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,7,0,5,80,80,0,1
Style: Overlay,{font},64,&H00FFFFFF,&H00FFFFFF,&HB4101418,&H00000000,-1,0,0,0,100,100,0,0,3,18,0,8,90,90,430,1
Style: Pill,{font},50,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,3,22,0,8,70,70,150,1
Style: Hook,{font},92,&H00101418,&H00101418,&H0041B0F5,&H00000000,-1,0,0,0,100,100,0,0,3,26,0,5,70,70,0,1
Style: Num,{font},260,&H0041B0F5,&H0041B0F5,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,8,6,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    if fmt == "C":
        ev.append(f"Dialogue: 2,{_ass_time(0)},{_ass_time(total)},Pill,,0,0,0,,{_esc(payload['creative']['header_pill'])}")
    nums = {i["n"] for i in payload["creative"].get("countdown", [])}
    # First 3 seconds: the hook slams in big, dark-on-gold, centre screen, from frame 0
    hook_txt = (payload.get("hook") or {}).get("text_overlay") or timeline[0]["on_screen_text"]
    hook_end = min(3.0, total)
    ev.append(f"Dialogue: 4,{_ass_time(0)},{_ass_time(hook_end)},Hook,,0,0,0,,"
              f"{{\\pos(540,820)\\fscx118\\fscy118\\t(0,160,\\fscx100\\fscy100)\\fad(0,120)}}{_esc(hook_txt)}")
    for k, seg in enumerate(timeline):
        s, e = seg["start"], seg["end"]
        if k == 0:
            s = max(s, hook_end)  # the regular overlay waits until the hook card leaves
            if s >= e:
                s = e
        if s < e:
            ev.append(f"Dialogue: 1,{_ass_time(s)},{_ass_time(e)},Overlay,,0,0,0,,{{\\fad(80,0)}}{_esc(seg['on_screen_text'])}")
        s = seg["start"]
        first = seg["on_screen_text"].split(".")[0].strip()
        if fmt == "C" and first.isdigit() and int(first) in nums:  # big countdown number slam
            ev.append(f"Dialogue: 3,{_ass_time(s)},{_ass_time(min(e, s + 1.2))},Num,,0,0,0,,"
                      f"{{\\pos(540,760)\\fscx140\\fscy140\\t(0,180,\\fscx100\\fscy100)}}{first}")
        # word-by-word kinetic captions in 3-word groups, active word in gold, centred lower third
        words = seg["words"]
        for gi in range(0, len(words), 3):
            group = words[gi:gi + 3]
            for wi, w in enumerate(group):
                ws = s + w["start"]
                we = s + (group[wi + 1]["start"] if wi + 1 < len(group) else w["end"] + 0.05)
                if gi + 3 < len(words) and wi == len(group) - 1:
                    we = s + words[gi + 3]["start"]
                parts = []
                for j, x in enumerate(group):
                    t = _esc(x["word"]).upper()
                    parts.append("{\\c&H0041B0F5&\\fscx108\\fscy108}" + t + "{\\c&H00FFFFFF&\\fscx100\\fscy100}" if j == wi else t)
                ev.append(f"Dialogue: 0,{_ass_time(ws)},{_ass_time(min(we, e))},Kinetic,,0,0,0,,{{\\pos(540,1400)}}{' '.join(parts)}")
    return head + "\n".join(ev) + "\n"


# ------------------------------------------------------------------ video
def _clip_filter(first: bool) -> str:
    zoom = 1.12 if first else 1.0  # punch-in on the hook = pattern interrupt
    return (f"scale={int(W * zoom)}:{int(H * zoom)}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},setsar=1,fps=30,format=yuv420p")


def assemble(payload: dict, out_path: str, stub: bool = False) -> dict:
    cfg = settings()
    vcfg = cfg["voice"]
    font = "Inter"
    segs = payload["creative"]["segments"]
    voice, speed = payload["voiceover"]["voice"], payload["voiceover"]["speed"]
    used_ids: list[str] = []
    report = {"segments": [], "voice": voice, "speed": speed}

    with tempfile.TemporaryDirectory(prefix="alm_") as tmp:
        tmp = Path(tmp)
        timeline, t = [], 0.0
        last_src = None
        vparts, aparts = [], []
        for i, seg in enumerate(segs):
            mp3 = str(tmp / f"v{i}.mp3")
            words = tts_segment(seg["voiceover"], voice, speed, mp3, stub)
            dur = probe_duration(mp3) + BREATH_S
            timeline.append({**seg, "start": t, "end": t + dur, "words": words})
            # padded voice part (exact length = dur)
            wav = str(tmp / f"v{i}.wav")
            run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3, "-af", f"apad=whole_dur={dur:.3f}",
                 "-ar", "48000", "-ac", "2", wav])
            aparts.append(wav)
            # footage
            clip_path = None
            if stub:
                clip_path = str(tmp / f"src{i}.mp4")
                run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                     f"testsrc2=size=1080x1920:rate=30:duration={dur + 0.5:.2f}", clip_path])
            else:
                fcfg = cfg.get("footage", {})
                if fcfg.get("source", "ai_first") == "ai_first" and not report.get("ai_disabled"):
                    from .ai_visuals import VisualError, make_clip
                    try:
                        ai_left = fcfg.get("ai_video_clips_per_reel", 2) - sum(
                            1 for s in report["segments"] if s.get("source") == "ai_video")
                        c = make_clip(seg, payload, dur, tmp, i, allow_ai_video=ai_left > 0)
                        clip_path = c["path"]
                        report["segments"].append({"source": c["source"], "prompt": c["prompt"][-160:]})
                    except VisualError as exc:
                        report.setdefault("ai_fallbacks", []).append(f"seg {i}: {exc}")
                        report["ai_disabled"] = True  # keep the rest of this reel visually consistent (stock)
            if not clip_path and not stub:
                from .footage import pick_clip
                for q in [seg["broll_query"]] + random.sample(GENERIC_QUERIES, 3):
                    c = pick_clip(q, dur, tmp, set(used_ids))
                    if c:
                        clip_path = c["path"]
                        used_ids.append(c["id"])
                        report["segments"].append({"query": q, "clip": c["id"], "credit": c["credit"],
                                                   "res": f"{c['w']}x{c['h']}"})
                        break
                if not clip_path:  # last resorts so one hard scene never costs the whole reel
                    try:
                        from .ai_visuals import make_clip as _mk
                        c = _mk(seg, payload, dur, tmp, i, allow_ai_video=False)
                        clip_path = c["path"]
                        report["segments"].append({"source": c["source"], "prompt": c["prompt"][-160:]})
                    except Exception:  # noqa: BLE001
                        if last_src:
                            clip_path = last_src
                            report["segments"].append({"source": "reused_previous_clip"})
                if not clip_path:  # final fallback: branded moving background, the captions carry the scene
                    clip_path = str(tmp / f"brand{i}.mp4")
                    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                         f"gradients=s={W}x{H}:c0=0x2C3540:c1=0x1B222B:c2=0x3A4656:x0=0:y0=0:x1={W}:y1={H}:"
                         f"speed=0.012:rate=30:d={dur + 0.5:.2f}", "-vf", "noise=alls=5:allf=t,format=yuv420p",
                         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", clip_path])
                    report["segments"].append({"source": "brand_background"})
            last_src = clip_path
            part = str(tmp / f"p{i}.mp4")
            run(["ffmpeg", "-y", "-loglevel", "error", "-i", clip_path, "-t", f"{dur:.3f}", "-an",
                 "-vf", _clip_filter(i == 0), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", part])
            vparts.append(part)
            t += dur

        total = t
        # concat video + voice
        lst = tmp / "v.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in vparts))
        silent = str(tmp / "silent.mp4")
        run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", silent])
        alst = tmp / "a.txt"
        alst.write_text("".join(f"file '{p}'\n" for p in aparts))
        voice_wav = str(tmp / "voice.wav")
        run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(alst), voice_wav])

        # captions
        ass = tmp / "captions.ass"
        ass.write_text(build_ass(payload, timeline, total, font), encoding="utf-8")
        fontsdir = Path(__import__("os").environ.get("ALM_FONT_DIR", str(ROOT / "assets" / "fonts")))

        # audio: voice -> -14 LUFS; optional music bed 24 dB under, ducked by voice
        music = sorted((ROOT / "assets" / "music").glob("*.mp3"))
        lufs, tp, duck = vcfg["loudness_lufs"], vcfg["true_peak_db"], vcfg["music_duck_db"]
        inputs = ["-i", silent, "-i", voice_wav]
        if music:
            inputs += ["-stream_loop", "-1", "-i", str(random.choice(music))]
            af = (f"[1:a]loudnorm=I={lufs}:TP={tp}:LRA=11,asplit=2[vo][sc];"
                  f"[2:a]loudnorm=I={lufs + duck}:TP={tp}:LRA=11,atrim=0:{total:.3f}[bed];"
                  f"[bed][sc]sidechaincompress=threshold=0.05:ratio=6:attack=20:release=300[ducked];"
                  f"[vo][ducked]amix=inputs=2:duration=first:normalize=0,loudnorm=I={lufs}:TP={tp}:LRA=11[a]")
        else:
            af = f"[1:a]loudnorm=I={lufs}:TP={tp}:LRA=11[a]"
        vf = f"[0:v]subtitles={ass}:fontsdir={fontsdir}[v]"
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", f"{vf};{af}",
             "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
             "-profile:v", "high", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
             "-movflags", "+faststart", "-t", f"{total:.3f}", out_path])

    if not stub and used_ids:
        from .footage import record_used
        record_used(used_ids)
    report.update({"duration_s": round(total, 2), "out": out_path})
    return report


if __name__ == "__main__":
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(json.dumps(assemble(data, sys.argv[2], stub="--stub" in sys.argv), indent=2))
