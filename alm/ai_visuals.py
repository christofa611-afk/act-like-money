"""AI visuals for Reels: realistic still -> moving clip, fully automatic.

Chain per segment (first success wins, so a post is never blocked):
  1. FLUX.1-schnell (Hugging Face Space, free) makes a photorealistic 9:16 still
     from the segment's scene description.
  2. LTX-Video (Hugging Face Space, free ZeroGPU quota) turns the still into a
     real moving clip, for up to `ai_video_clips_per_reel` segments (the hook first),
     because the free GPU quota is a few minutes a day.
  3. Every other segment gets cinematic camera motion on the AI still
     (slow push-in / pan with film grain) rendered locally by FFmpeg.
  4. If image generation is unavailable, the caller falls back to stock footage.

HF_TOKEN (free Hugging Face account, read token) raises the daily GPU quota;
without it the anonymous quota is used and step 2 is often skipped.
All posts are already published with Meta's AI label on.
"""
from __future__ import annotations

import os
import shutil
import zlib
import subprocess
from pathlib import Path

from PIL import Image, ImageFilter, ImageStat

W, H = 1080, 1920
IMG_SPACE = "black-forest-labs/FLUX.1-schnell"
VID_SPACE = "Lightricks/ltx-video-distilled"
STYLE = ("photorealistic candid documentary photo, natural soft light, shot on 35mm, realistic skin texture, "
         "ordinary modern home or street, muted warm tones, no text, no logos, no watermark, "
         "hands relaxed or out of frame, medium shot")
REGION_LOOK = {"US": "American", "UK": "British", "CA": "Canadian", "AU": "Australian", "NZ": "New Zealand",
               "IE": "Irish", "EU": "European", "SG": "Singaporean", "AE": "Dubai"}


class VisualError(RuntimeError):
    pass


def _client(space: str):
    from gradio_client import Client
    tok = os.environ.get("HF_TOKEN") or None
    try:
        return Client(space, token=tok, verbose=False)  # gradio_client >= 1.x
    except TypeError:
        return Client(space, hf_token=tok)  # older releases


def scene_prompt(seg: dict, payload: dict) -> str:
    regions = (payload.get("pain_point") or {}).get("region_focus") or ["US"]
    look = REGION_LOOK.get(regions[0], "")
    scene = seg.get("broll_query") or seg.get("visual_note") or "person budgeting at a kitchen table"
    return f"{STYLE}, {look} setting, {scene}"


def _sharp_enough(path: str) -> bool:
    im = Image.open(path).convert("L").resize((540, 960))
    edges = ImageStat.Stat(im.filter(ImageFilter.FIND_EDGES)).var[0]
    return edges > 40 and ImageStat.Stat(im).stddev[0] > 25  # not blank, not mush


def gen_image(prompt: str, seed: int, out: str) -> str:
    try:
        res = _client(IMG_SPACE).predict(prompt=prompt, seed=seed, randomize_seed=False, width=768, height=1344,
                                         num_inference_steps=4, api_name="/infer")
    except Exception as exc:  # noqa: BLE001
        raise VisualError(f"image generation failed: {str(exc)[:200]}") from exc
    src = res[0] if isinstance(res, (list, tuple)) else res
    src = src.get("path") if isinstance(src, dict) else src
    im = Image.open(src).convert("RGB").resize((W, H), Image.LANCZOS)
    im.save(out, quality=95)
    if not _sharp_enough(out):
        raise VisualError("generated image failed the clarity check")
    return out


def ai_motion(img: str, prompt: str, dur: float, out: str, seed: int) -> str:
    """Real image-to-video (LTX). Raises VisualError when quota/space is unavailable."""
    from gradio_client import handle_file
    try:
        res = _client(VID_SPACE).predict(
            prompt=f"subtle natural motion, {prompt[:300]}, static camera, realistic",
            negative_prompt="worst quality, inconsistent motion, blurry, jittery, distorted, text, deformed hands",
            input_image_filepath=handle_file(img), input_video_filepath=None, height_ui=768, width_ui=448,
            mode="image-to-video", duration_ui=min(4.0, max(2.0, dur)), ui_frames_to_use=9, seed_ui=seed,
            randomize_seed=False, ui_guidance_scale=1, improve_texture_flag=True, api_name="/image_to_video")
    except Exception as exc:  # noqa: BLE001
        raise VisualError(f"image-to-video failed: {str(exc)[:200]}") from exc
    vid = res[0] if isinstance(res, (list, tuple)) else res
    vid = vid.get("video") if isinstance(vid, dict) else vid
    # stretch gently to the segment length, upscale to 1080x1920
    src_dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", vid],
                                   capture_output=True, text=True).stdout.strip() or 3)
    factor = max(1.0, dur / max(src_dur, 0.5))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", vid, "-an", "-vf",
                    f"setpts={factor:.3f}*PTS,minterpolate=fps=30:mi_mode=blend,scale={W}:{H}:flags=lanczos,setsar=1,format=yuv420p",
                    "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", out], check=True)
    return out


def camera_motion(img: str, dur: float, out: str, idx: int) -> str:
    """Cinematic push-in / pan on a still, with light grain so it reads as footage."""
    frames = max(1, int(dur * 30))
    moves = [
        f"z='min(zoom+{0.10 / frames:.6f},1.10)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",            # push in
        f"z='1.10-{0.10 / frames:.6f}*on':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",                    # pull out
        f"z=1.10:x='(iw-iw/zoom)*on/{frames}':y='ih/2-(ih/zoom/2)'",                                      # pan right
        f"z=1.10:x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)'",                                  # pan left
    ]
    vf = (f"scale={W * 2}:{H * 2}:flags=lanczos,zoompan={moves[idx % len(moves)]}:d={frames}:s={W}x{H}:fps=30,"
          "noise=alls=4:allf=t,setsar=1,format=yuv420p")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", img, "-vf", vf, "-t", f"{dur:.3f}",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", out], check=True)
    return out


def make_clip(seg: dict, payload: dict, dur: float, workdir: Path, idx: int, allow_ai_video: bool) -> dict:
    """Returns {'path', 'source', 'prompt'} or raises VisualError (caller falls back to stock)."""
    if not shutil.which("ffmpeg"):
        raise VisualError("ffmpeg missing")
    prompt = scene_prompt(seg, payload)
    seed = zlib.crc32(f"{payload.get('post_id')}:{idx}".encode()) % 2_000_000_000
    img = gen_image(prompt, seed, str(workdir / f"ai{idx}.jpg"))
    out = str(workdir / f"ai{idx}.mp4")
    if allow_ai_video:
        try:
            return {"path": ai_motion(img, seg.get("broll_query", ""), dur, out, seed), "source": "ai_video", "prompt": prompt}
        except VisualError:
            pass
    return {"path": camera_motion(img, dur, out, idx), "source": "ai_image_motion", "prompt": prompt}
