#!/usr/bin/env python3
"""Alash карточкалары (1080x1350): матч нәтижесі және бүгінгі матчтар."""
import io
import urllib.request
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageStat

BASE = Path(__file__).resolve().parent
W, H, M = 1080, 1350, 72
MAX_ROWS = 6
BG, WHITE, GREY, LINE = (13, 14, 16), (242, 242, 242), (138, 141, 147), (58, 60, 65)


def font(size, weight):
    f = ImageFont.truetype(str(BASE / "assets/fonts/Montserrat.ttf"), size)
    f.set_variation_by_name(weight)
    return f


def fit(d, text, weight, width, start, low=30):
    """Мәтінді енге сыйғызады; ең кіші өлшемде де сыймаса, қысқартады."""
    for size in range(start, low - 1, -2):
        f = font(size, weight)
        if d.textlength(text, font=f) <= width:
            return text, f
    while text and d.textlength(text + "…", font=f) > width:
        text = text[:-1]
    return text.rstrip() + "…", f


def logo(height, alpha=1.0):
    im = Image.open(BASE / "assets/alash_logo.png").convert("RGBA")
    im = im.resize((round(im.width * height / im.height), height), Image.LANCZOS)
    im.putalpha(im.getchannel("A").point(lambda v: int(v * alpha)))
    return im


def fetch_logo(url):
    """PandaScore image_url -> RGBA. Кез келген қатеде None: карточка логотипсіз шығады."""
    if not url:
        return None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "AlashCS2Bot/1.0 (+https://t.me/alash_news)"}), timeout=15) as r:
            im = Image.open(io.BytesIO(r.read(8_000_000))).convert("RGBA")
        return im.crop(im.getchannel("A").getbbox() or (0, 0, *im.size))
    except Exception as e:
        print("Логотип жүктелмеді:", e)
        return None


def put_logo(img, im, x, cy, size, dim=False):
    """Логотипті size шаршысына салады; қараңғы логотиптің астына ашық төсеніш қояды."""
    im = im.copy()
    a = im.getchannel("A")
    dark = ImageStat.Stat(im.convert("L"), a.point(lambda v: 255 if v > 40 else 0)).mean[0] < 75
    y = cy - size // 2
    if dark:
        mask = Image.new("L", (size * 4, size * 4), 0)      # 4x салып кішірейту: бұрыштары тегіс шығады
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, size * 4 - 1, size * 4 - 1), size * 4 // 6, fill=255)
        img.paste((150, 152, 156) if dim else WHITE, (x, y), mask.resize((size, size), Image.LANCZOS))
    box = int(size * .8) if dark else size
    k = min(box / im.width, box / im.height)
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    if dim:
        im.putalpha(im.getchannel("A").point(lambda v: int(v * .55)))
    img.paste(im, (x + (size - im.width) // 2, cy - im.height // 2), im)


def base():
    img = Image.new("RGB", (W, H), BG)
    big = logo(1180, .085)
    img.paste(big, (W - 800, -110), big)
    small = logo(84)
    img.paste(small, (M, 64), small)
    d = ImageDraw.Draw(img)
    d.text((M + small.width + 24, 106), "ALASH NEWS", font=font(34, "ExtraBold"), fill=WHITE, anchor="lm")
    d.text((M, H - 74), "t.me/alash_news", font=font(32, "SemiBold"), fill=GREY, anchor="lm")
    return img, d


def png(img):
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


def result_card(winner, ws, loser, ls, event, stage="", bo=None, wlogo=None, llogo=None):
    img, d = base()
    for y, name, score, col, wt, lg in ((500, winner, ws, WHITE, "Black", wlogo), (780, loser, ls, GREY, "Bold", llogo)):
        d.text((W - M, y), str(score), font=font(290, wt), fill=col, anchor="rm")
        x = M
        if lg:
            put_logo(img, lg, M, y, 170, dim=col == GREY)
            x += 170 + 36
        right = W - M - d.textlength(str(score), font=font(290, wt)) - 40
        t, f = fit(d, name, wt, right - x, 124, 40)
        d.text((x, y), t, font=f, fill=col, anchor="lm")
    d.line((M, 640, W - M, 640), fill=LINE, width=3)
    d.line((M, 990, W - M, 990), fill=LINE, width=3)
    t, f = fit(d, event, "Bold", W - 2 * M, 50)
    d.text((M, 1056), t, font=f, fill=WHITE, anchor="lm")
    sub = " · ".join(x for x in (stage, f"BO{bo}" if bo else "") if x)
    t, f = fit(d, sub, "SemiBold", W - 2 * M, 40)
    d.text((M, 1124), t, font=f, fill=GREY, anchor="lm")
    return png(img)


def today_card(date, event, matches):
    """matches: [(уақыт, A, B, bo, логоA, логоB)], артығы «тағы N матч» болып шығады."""
    img, d = base()
    d.text((M, 285), "Бүгінгі матчтар", font=font(92, "Black"), fill=WHITE, anchor="lm")
    t, f = fit(d, f"{date} · {event}", "SemiBold", W - 2 * M, 38)
    d.text((M, 372), t, font=f, fill=GREY, anchor="lm")
    top, step = 440, 128
    for i, (tm, a, b, bo, la, lb) in enumerate(matches[:MAX_ROWS]):
        y = top + i * step
        d.line((M, y, W - M, y), fill=LINE, width=3)
        mid = y + step // 2
        d.text((M, mid), tm, font=font(50, "ExtraBold"), fill=WHITE, anchor="lm")
        for x, name, lg in ((M + 180, a, la), (M + 510, b, lb)):
            if lg:
                put_logo(img, lg, x, mid, 64)
            t, f = fit(d, name, "Bold", 220, 42, 26)
            d.text((x + 80, mid), t, font=f, fill=WHITE, anchor="lm")
        if bo:
            d.text((W - M, mid), f"BO{bo}", font=font(34, "SemiBold"), fill=GREY, anchor="rm")
    if len(matches) > MAX_ROWS:
        d.text((W - M, H - 74), f"тағы {len(matches) - MAX_ROWS} матч", font=font(32, "SemiBold"), fill=WHITE, anchor="rm")
    return png(img)


def news_card(headline, tag="CS2 жаңалықтары"):
    """Жаңалық карточкасы: тек біздің тақырып пен бренд, 1080x1080."""
    global H
    old, H = H, 1080
    try:
        img, d = base()
    finally:
        H = old
    size = 118
    while True:                                     # сөзбен тасымалдап, 5 жолға сыйғызады
        f, lines = font(size, "Black"), [""]
        for w in headline.split():
            t = (lines[-1] + " " + w).strip()
            if d.textlength(t, font=f) <= W - 2 * M:
                lines[-1] = t
            else:
                lines.append(w)
        if (len(lines) <= 5 and all(d.textlength(x, font=f) <= W - 2 * M for x in lines)) or size <= 48:
            break
        size -= 4
    step = int(size * 1.14)
    y = 910 - step * len(lines)
    d.text((M, y - 46), tag, font=font(34, "SemiBold"), fill=GREY, anchor="lm")
    for i, x in enumerate(lines):
        d.text((M, y + i * step + step // 2), x, font=f, fill=WHITE, anchor="lm")
    return png(img)


def top20_card(rank, name, team, rating, stats, honours, year=2026, photo=None, credit=""):
    """HLTV Top 20 ойыншысы, өз дизайнымыз. stats: [(атауы, мәні)] 4-ке дейін; honours: [(атауы, мәтіні)] 2-ге дейін."""
    img, d = base()
    if photo:                                       # фонсыз RGBA; бөлгіш сызықтан жоғары, оң жақта
        ph = photo.convert("RGBA")
        ph = ph.crop(ph.getchannel("A").getbbox() or (0, 0, *ph.size))
        k = min(570 / ph.height, 470 / ph.width)
        ph = ph.resize((round(ph.width * k), round(ph.height * k)), Image.LANCZOS)
        img.paste(ph, (W - M - ph.width, 730 - ph.height), ph)
    d.text((W - M, 106), f"HLTV Top 20, {year}", font=font(32, "SemiBold"), fill=GREY, anchor="rm")
    d.text((M - 8, 335), f"#{rank}", font=font(200 if photo else 270, "Black"), fill=WHITE, anchor="lm")
    t, f = fit(d, name, "Black", 440 if photo else W - 2 * M, 130, 44)
    d.text((M, 560), t, font=f, fill=WHITE, anchor="lm")
    d.text((M, 660), team, font=font(46, "SemiBold"), fill=GREY, anchor="lm")
    if photo:
        stats = [("Рейтинг", rating)] + list(stats[:3])
    else:
        d.text((W - M, 300), rating, font=font(120, "Black"), fill=WHITE, anchor="rm")
        d.text((W - M, 390), "жылдық рейтинг", font=font(32, "SemiBold"), fill=GREY, anchor="rm")
    d.line((M, 730, W - M, 730), fill=LINE, width=3)
    col = (W - 2 * M) / max(1, len(stats))
    for i, (k, v) in enumerate(stats[:4]):
        x = M + i * col
        t, f = fit(d, v, "ExtraBold", col - 24, 64, 34)
        d.text((x, 795), t, font=f, fill=WHITE, anchor="lm")
        d.text((x, 858), k, font=font(30, "SemiBold"), fill=GREY, anchor="lm")
    y = 920
    for k, v in honours[:2]:
        d.line((M, y, W - M, y), fill=LINE, width=3)
        d.text((M, y + 48), k, font=font(30, "SemiBold"), fill=GREY, anchor="lm")
        t, f = fit(d, v, "Bold", W - 2 * M, 44, 28)
        d.text((M, y + 100), t, font=f, fill=WHITE, anchor="lm")
        y += 150
    d.text((W - M, H - 74), "Дерек: HLTV" + (f" · Фото: {credit}" if credit else ""), font=font(32, "SemiBold"), fill=GREY, anchor="rm")
    return png(img)
