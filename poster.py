#!/usr/bin/env python3
"""
HLTV Top 20 постері (1080×1350, Telegram/Instagram тік формат).

make_poster(rank, name, team, bio, year, photo=None) -> PNG байттары.
Фото: assets/players/<ник>.png (фоны алынған PNG болса — ең әдемі).
Фото болмаса, орынды үлкен рейтинг саны толтырады.
"""
import io
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

BASE = Path(__file__).resolve().parent
FONT = BASE / "assets" / "fonts" / "Montserrat.ttf"
PLAYERS = BASE / "assets" / "players"

W, H = 1080, 1350
BG = (10, 12, 18)
ACCENT = (242, 183, 5)        # алтын — Alash брендінің түсіне ауыстыруға болады
WHITE = (245, 246, 250)
MUTED = (150, 156, 170)


def font(size, weight="Bold"):
    f = ImageFont.truetype(str(FONT), size)
    f.set_variation_by_name(weight)
    return f


def fit(draw, text, weight, max_w, start, min_size=40):
    size = start
    while size > min_size:
        f = font(size, weight)
        if draw.textlength(text, font=f) <= max_w:
            return f
        size -= 4
    return font(min_size, weight)


def photo_for(name):
    for ext in ("png", "webp", "jpg", "jpeg"):
        p = PLAYERS / f"{name.lower()}.{ext}"
        if p.exists():
            return p
    return None


def make_poster(rank, name, team=None, bio=None, year=2026, photo=None):
    img = Image.new("RGB", (W, H), BG)

    # фон: жоғарыдан төмен жұмсақ жарық + диагональ алтын жолақ
    glow = Image.new("L", (W, H), 0)
    gd = ImageDraw.Draw(glow)
    gd.ellipse((W * 0.25, -H * 0.25, W * 1.35, H * 0.65), fill=90)
    glow = glow.resize((W // 4, H // 4)).filter(ImageFilter.GaussianBlur(40)).resize((W, H))
    img = Image.composite(Image.new("RGB", (W, H), (40, 34, 14)), img, glow)
    d = ImageDraw.Draw(img)
    d.polygon([(W * 0.62, 0), (W * 0.70, 0), (W * 0.30, H), (W * 0.22, H)], fill=(22, 20, 14))

    src = photo or photo_for(name)

    # артқы фондағы үлкен сан (фото болмаса — үлкенірек, ортада)
    num = str(rank)
    big = font(760 if not src else 560, "Black")
    bw = d.textlength(num, font=big)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bx = (W - bw) // 2 + 120 if not src else W - bw - 20
    ImageDraw.Draw(layer).text((bx, 150 if not src else 70), num, font=big,
                               fill=(255, 255, 255, 26 if not src else 18))
    img.paste(layer, (0, 0), layer)

    # ойыншы фотосы
    if src:
        ph = Image.open(src).convert("RGBA")
        target_h = int(H * 0.78)
        ph = ph.resize((int(ph.width * target_h / ph.height), target_h), Image.LANCZOS)
        x = W - ph.width + int(ph.width * 0.06)
        y = H - 300 - target_h + 160
        img.paste(ph, (x, y), ph)
        # төменгі бөлікке қараңғы градиент — мәтін оқылсын
        grad = Image.linear_gradient("L").resize((W, int(H * 0.55)))
        shade = Image.new("RGB", grad.size, BG)
        img.paste(shade, (0, H - grad.height), grad)

    d = ImageDraw.Draw(img)

    # жоғарғы жол
    d.text((64, 60), f"HLTV TOP 20 · {year}", font=font(34, "ExtraBold"), fill=ACCENT)
    tag = "@alash_news"
    tf = font(30, "SemiBold")
    d.text((W - 64 - d.textlength(tag, font=tf), 64), tag, font=tf, fill=MUTED)

    # орын
    d.text((56, 130), f"#{rank}", font=font(230, "Black"), fill=ACCENT)

    # төменгі блок
    y = H - 470
    nf = fit(d, name, "Black", W - 128, 150)
    d.text((60, y), name, font=nf, fill=WHITE)
    y += nf.size + 20
    if team:
        d.rectangle((64, y + 8, 64 + 8, y + 52), fill=ACCENT)
        d.text((92, y), team.upper(), font=font(46, "Bold"), fill=WHITE)
        y += 80
    if bio:
        bf = font(31, "Medium")
        for line in textwrap.wrap(bio, width=52)[:4]:
            d.text((64, y), line, font=bf, fill=MUTED)
            y += 44

    # төменгі алтын жолақ
    d.rectangle((0, H - 14, W, H), fill=ACCENT)

    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


if __name__ == "__main__":
    import json, sys
    bios = json.loads((BASE / "top20_bios.json").read_text(encoding="utf-8"))
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/poster_test.png")
    out.write_bytes(make_poster(1, "ZywOo", "Vitality", bios["zywoo"]))
    print(out)
