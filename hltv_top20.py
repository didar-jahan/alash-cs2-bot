#!/usr/bin/env python3
"""
HLTV Top 20 бақылаушысы.
HLTV RSS-тен «Top 20 players of YYYY: NAME (N)» мақалаларын тауып,
@alash_news арнасына қазақша қысқа пост жібереді және бекітілген тізімді жаңартады.

Іске қосу:  python hltv_top20.py            (қалыпты)
            python hltv_top20.py --dry-run  (жарияламай, тек экранға)
"""
import argparse, html, json, os, re, sys, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

import cs2_results_bot as core

BASE = Path(__file__).resolve().parent
STATE = core.STATE_DIR / "top20_state.json"
BIOS = BASE / "top20_bios.json"
RSS_URL = "https://www.hltv.org/rss/news"
UA = "Mozilla/5.0 (compatible; AlashCS2Bot/1.0; +https://t.me/alash_news)"

RX_MAIN = re.compile(r"^\s*top\s*20\s+players\s+of\s+(\d{4})\s*:\s*(.+?)\s*\(\s*#?(\d{1,2})\s*\)\s*$", re.I)
RX_BEST = re.compile(r"^\s*(\S+)\s+is\s+the\s+(?:(2nd|second|3rd|third)[- ])?best\s+player\s+of\s+(\d{4})", re.I)
RANK_WORDS = {None: 1, "2nd": 2, "second": 2, "3rd": 3, "third": 3}


def season_year(now=None):
    now = now or datetime.now(timezone.utc)
    return now.year if now.month >= 6 else now.year - 1


def fetch_rss():
    import time, urllib.error
    last = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(RSS_URL, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml"})
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read().decode("utf-8", "replace")
            break
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            print(f"RSS қатесі ({attempt + 1}/4): {e}")
            time.sleep(10 * (attempt + 1))
    else:
        raise RuntimeError(f"HLTV RSS ашылмады: {last}")
    items = []
    for raw in re.findall(r"<item>(.*?)</item>", body, re.S):
        def tag(t):
            m = re.search(rf"<{t}[^>]*>(.*?)</{t}>", raw, re.S)
            return html.unescape(m.group(1).strip()) if m else ""
        items.append({"title": tag("title"), "link": tag("link"), "guid": tag("guid")})
    return items


def parse_title(title, year):
    """(rank, name) немесе None. Top 20 тақырыбы, бірақ түсініксіз болса — ValueError."""
    m = RX_MAIN.match(title)
    if m and int(m.group(1)) == year:
        return int(m.group(3)), m.group(2).strip()
    m = RX_BEST.match(title)
    if m and int(m.group(3)) == year:
        return RANK_WORDS[(m.group(2) or "").lower() or None], m.group(1).strip()
    t = title.lower()
    if f"top 20 players of {year}" in t and "introduction" not in t:
        # Top 20 туралы, бірақ ойыншы/орын табылмады: шолу, видео т.б. болуы мүмкін
        if re.search(r"\(\s*#?\d{1,2}\s*\)", title):
            raise ValueError(f"Тақырып түсініксіз: {title!r}")
    return None


def team_for(name):
    token = os.environ.get("PANDASCORE_TOKEN")
    if not token:
        return None
    url = "https://api.pandascore.co/csgo/players?" + urllib.parse.urlencode({"search[name]": name, "per_page": 10})
    try:
        ps = core.http_json(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    except Exception:
        return None
    for p in ps:
        if (p.get("name") or "").lower() == name.lower():
            t = p.get("current_team") or {}
            return t.get("acronym") or t.get("name")
    return None


def tg(method, payload):
    url = f"https://api.telegram.org/bot{core.need('TELEGRAM_BOT_TOKEN')}/{method}"
    res = core.http_json(url, data=payload)
    if not res.get("ok"):
        raise RuntimeError(f"Telegram {method}: {res}")
    return res.get("result")


def who(e):
    return html.escape(e["name"]) + (f" ({html.escape(e['team'])})" if e.get("team") else "")


def bio_for(name):
    try:
        bios = json.loads(BIOS.read_text(encoding="utf-8"))
    except Exception:
        return None
    return bios.get(name.lower())


def entry_post(rank, e, year):
    lines = [f"🏆 <b>HLTV Top 20 — {year}</b>", "", f"<b>#{rank}</b> — {who(e)}"]
    bio = bio_for(e["name"])
    if bio:
        lines += ["", html.escape(bio)]
    lines += ["", f'Дереккөз: <a href="{html.escape(e["link"])}">HLTV</a>']
    return "\n".join(lines)


def list_post(entries, year):
    lines = [f"📋 <b>HLTV Top 20 — {year}</b>", ""]
    for r in sorted((int(k) for k in entries), reverse=True):
        lines.append(f"{r}. {who(entries[str(r)])}")
    if len(entries) < 20:
        lines += ["", "🔄 Тізім күн сайын толықтырылады"]
    lines += ["", "Дереккөз: HLTV"]
    return "\n".join(lines)


def send_photo(png, caption):
    """multipart/form-data арқылы sendPhoto."""
    import uuid
    b = uuid.uuid4().hex
    parts = []
    for k, v in (("chat_id", core.need("TELEGRAM_CHANNEL_ID")), ("caption", caption), ("parse_mode", "HTML")):
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="top20.png"\r\n'
                 f'Content-Type: image/png\r\n\r\n'.encode() + png + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{core.need('TELEGRAM_BOT_TOKEN')}/sendPhoto",
        data=b"".join(parts), headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.loads(r.read())
    if not res.get("ok"):
        raise RuntimeError(f"Telegram sendPhoto: {res}")


def send_entry(rank, e, year, post):
    # TOP20_MODE=preview (әдепкі): мәтін + HLTV мақаласының үлкен превьюі (HLTV-дің өз суреті).
    # TOP20_MODE=poster: біздің постер (poster.py).
    if os.environ.get("TOP20_MODE", "preview") != "poster":
        tg("sendMessage", {"chat_id": core.need("TELEGRAM_CHANNEL_ID"), "text": post,
                           "parse_mode": "HTML",
                           "link_preview_options": {"url": e["link"], "prefer_large_media": True,
                                                    "show_above_text": False}})
        return
    try:
        import poster
        png = poster.make_poster(rank, e["name"], e.get("team"), bio_for(e["name"]), year)
        send_photo(png, post)
    except Exception as err:
        print("Постер жіберілмеді, мәтін жіберемін:", err)
        tg("sendMessage", {"chat_id": core.need("TELEGRAM_CHANNEL_ID"), "text": post,
                           "parse_mode": "HTML", "disable_web_page_preview": True})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rss-file", help="тест үшін RSS орнына жергілікті файл")
    args = ap.parse_args()
    core.load_env(core.ENV_FILE)
    year = season_year()

    st = json.loads(STATE.read_text()) if STATE.exists() else {}
    if st.get("year") != year:
        st = {"year": year, "entries": {}, "seen": [], "list_msg_id": None}

    if args.rss_file:
        body = Path(args.rss_file).read_text()
        items = [{"title": t, "link": l, "guid": g} for t, l, g in json.loads(body)]
    else:
        items = fetch_rss()

    new = []
    for it in items:
        if it["guid"] in st["seen"]:
            continue
        p = parse_title(it["title"], year)
        if p:
            rank, name = p
            if str(rank) not in st["entries"]:
                new.append((rank, {"name": name, "team": None, "link": it["link"]}, it["guid"]))
    new.sort(key=lambda x: -x[0])

    if not new:
        print("Жаңа Top 20 жазбасы жоқ.")
        return

    for rank, e, guid in new:
        e["team"] = team_for(e["name"])
        post = entry_post(rank, e, year)
        if args.dry_run:
            print(post, "\n---")
        else:
            send_entry(rank, e, year, post)
        st["entries"][str(rank)] = e
        st["seen"].append(guid)

    lp = list_post(st["entries"], year)
    if args.dry_run:
        print(lp)
        return
    chat = core.need("TELEGRAM_CHANNEL_ID")
    if st.get("list_msg_id"):
        try:
            tg("editMessageText", {"chat_id": chat, "message_id": st["list_msg_id"], "text": lp,
                                   "parse_mode": "HTML", "disable_web_page_preview": True})
        except RuntimeError as err:
            if "not modified" not in str(err):
                raise
    else:
        msg = tg("sendMessage", {"chat_id": chat, "text": lp, "parse_mode": "HTML",
                                 "disable_web_page_preview": True})
        st["list_msg_id"] = msg["message_id"]
        try:
            tg("pinChatMessage", {"chat_id": chat, "message_id": msg["message_id"], "disable_notification": True})
        except RuntimeError as err:
            print("Бекіту сәтсіз:", err)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1))
    print(f"Жарияланды: {len(new)} жазба")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError) as e:
        print("ҚАТЕ:", e)
        sys.exit(1)
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(1)
