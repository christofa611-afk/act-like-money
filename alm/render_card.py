"""Format A renderer: 1080x1350 high-contrast financial breakdown card (Pillow).

Usage:
    python -m alm.render_card examples/sample_format_a.json out/card.png
Fonts: set ALM_FONT_BOLD / ALM_FONT_REGULAR to .ttf paths (the workflow
downloads Inter from its GitHub release). Falls back to DejaVu Sans.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1350
BG = "#2C3540"
WHITE = "#FFFFFF"
MUTED = "#AEB8C2"
GOLD = "#F5B041"
EMERALD = "#2ECC71"
DIVIDER = "#3D4855"
BAR_TEXT = "#1B222A"
PAD = 72
SYMBOLS = {"USD": "$", "CAD": "$", "AUD": "$", "NZD": "$", "SGD": "$", "GBP": "\u00a3", "EUR": "\u20ac"}

_FALLBACK_BOLD = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
_FALLBACK_REG = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]


def _font(bold: bool, size: int):
    env = os.environ.get("ALM_FONT_BOLD" if bold else "ALM_FONT_REGULAR")
    for path in ([env] if env else []) + (_FALLBACK_BOLD if bold else _FALLBACK_REG):
        if path and Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def _wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _money(amount: float, cur: str) -> str:
    sym = SYMBOLS.get(cur, "")
    sign = "\u2013" if amount < 0 else ""
    return f"{sign}{sym}{abs(amount):,.0f}"


def render(payload: dict, out_path: str) -> str:
    c = payload["creative"]
    m = payload["solution"]["realistic_math"]
    cur = m["currency"]
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # micro-badge (brand authority on every save/share)
    bf = _font(True, 22)
    badge = c["badge_text"]
    bw = d.textlength(badge, font=bf) + 44
    d.rounded_rectangle([PAD, 54, PAD + bw, 54 + 44], radius=22, outline=GOLD, width=2)
    d.ellipse([PAD + 14, 54 + 16, PAD + 26, 54 + 28], fill=GOLD)
    d.text((PAD + 34, 54 + 22), badge, font=bf, fill=GOLD, anchor="lm")

    # headline (auto-shrink to max 3 lines)
    y = 130
    for size in (64, 58, 52, 46):
        hf = _font(True, size)
        lines = _wrap(d, c["headline"], hf, W - 2 * PAD)
        if len(lines) <= 3:
            break
    for ln in lines:
        d.text((PAD, y), ln, font=hf, fill=WHITE)
        y += int(size * 1.15)
    y += 10
    sf = _font(False, 30)
    for ln in _wrap(d, c["subheadline"], sf, W - 2 * PAD)[:2]:
        d.text((PAD, y), ln, font=sf, fill=MUTED)
        y += 40
    y += 18
    d.line([PAD, y, W - PAD, y], fill=DIVIDER, width=2)
    y += 14

    # line items
    bar_h = 190
    footer_h = 56
    result_h = 110
    avail = H - bar_h - footer_h - result_h - y - 10
    n = len(m["line_items"])
    row_h = max(46, min(72, avail // n))
    fs = max(26, min(34, int(row_h * 0.5)))
    lf, af = _font(False, fs), _font(True, fs)
    for li in m["line_items"]:
        cy = y + row_h // 2
        col = GOLD if li.get("highlight") else WHITE
        d.text((PAD, cy), li["label"], font=lf, fill=col if li.get("highlight") else WHITE, anchor="lm")
        d.text((W - PAD, cy), _money(li["amount"], cur), font=af, fill=col, anchor="rm")
        y += row_h
        d.line([PAD, y, W - PAD, y], fill=DIVIDER, width=1)

    # result row
    y += 18
    rf = _font(True, 36)
    nf = _font(True, 60)
    d.text((PAD, y + 40), m["result_label"], font=rf, fill=WHITE, anchor="lm")
    d.text((W - PAD, y + 40), c["highlight_number"], font=nf, fill=EMERALD if m["result_amount"] >= 0 else GOLD, anchor="rm")

    # actionable step bar
    top = H - bar_h - footer_h
    d.rectangle([0, top, W, top + bar_h], fill=GOLD)
    kf = _font(True, 22)
    d.text((PAD, top + 30), "ACTIONABLE STEP", font=kf, fill=BAR_TEXT)
    tf = _font(True, 34)
    ty = top + 66
    step = _wrap(d, c["actionable_step"], tf, W - 2 * PAD)[:3]
    follow = payload.get("_follow")
    if follow and len(step) == 3:  # keep room for the follow line
        tf = _font(True, 28)
        step = _wrap(d, c["actionable_step"], tf, W - 2 * PAD)[:3]
    for ln in step:
        d.text((PAD, ty), ln, font=tf, fill=BAR_TEXT)
        ty += 44 if tf.size > 30 else 34
    if follow:
        d.text((PAD, top + bar_h - 20), follow, font=_font(False, 24), fill=BAR_TEXT, anchor="ls")

    # footer
    ff = _font(False, 20)
    d.text((PAD, H - footer_h // 2), "Educational example. Not financial advice. Your numbers will differ.",
           font=ff, fill=MUTED, anchor="lm")
    d.text((W - PAD, H - footer_h // 2), "Act Like Money", font=_font(True, 20), fill=GOLD, anchor="rm")

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG", optimize=True)
    return out_path


if __name__ == "__main__":
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(render(data, sys.argv[2] if len(sys.argv) > 2 else "out/card.png"))
