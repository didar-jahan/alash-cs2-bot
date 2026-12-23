#!/usr/bin/env python3
"""
HLTV Top 20 бақылаушысы.
HLTV RSS-тен «Top 20 players of YYYY: NAME (N)» мақалаларын тауып,
@alash_news арнасына қазақша қысқа пост жібереді және бекітілген тізімді жаңартады.

Іске қосу:  python hltv_top20.py            (қалыпты)
            python hltv_top20.py --dry-run  (жарияламай, тек экранға)
"""
import argparse, html, json, os, re, sys, time, urllib.parse, urllib.request
from contextlib import contextmanager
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


FALLBACK_MIN = 90      # иесі ештеңе баспаса, осынша минуттан кейін превьюмен шығады
DRAFT_NOTE = ("<i>Суретпен шығару үшін қолдануға рұқсаты бар суретті осы хабарламаға жауап (reply) етіп "
              f"сурет ретінде жіберіңіз. {FALLBACK_MIN} минуттан кейін өзі HLTV превьюімен шығады.</i>")


class Rejected(Exception):
    """Telegram сұрауды анық қабылдамады: ештеңе жарияланған жоқ."""


def tg_call(method, payload, timeout=30):
    """Қайталамайды: желі үзілсе, ерекшелік жоғары шығады (пост шықты ма, белгісіз)."""
    import urllib.error
    req = urllib.request.Request(f"https://api.telegram.org/bot{core.need('TELEGRAM_BOT_TOKEN')}/{method}",
                                 data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise Rejected(f"{method}: HTTP {e.code} {e.read()[:200].decode('utf-8', 'replace')}") from None
    if not res.get("ok"):
        raise Rejected(f"{method}: {res}")
    return res["result"]


@contextmanager
def locked():
    """Таймер мен жаңалық боты бір күйді бір уақытта өзгертпеуі үшін."""
    import fcntl
    with open(core.STATE_DIR / "top20.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def load_state(year=None):
    st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if year and st.get("year") != year:
        st = {"year": year, "entries": {}, "seen": [], "list_msg_id": None}
    return st


def save_state(st):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STATE)


def update_list(st):
    shown = {k: v for k, v in st["entries"].items() if v.get("status", "published") != "draft"}
    if not shown:
        return
    chat, lp = core.need("TELEGRAM_CHANNEL_ID"), list_post(shown, st["year"])
    try:
        if st.get("list_msg_id"):
            tg_call("editMessageText", {"chat_id": chat, "message_id": st["list_msg_id"], "text": lp,
                                        "parse_mode": "HTML", "link_preview_options": {"is_disabled": True}})
        else:
            msg = tg_call("sendMessage", {"chat_id": chat, "text": lp, "parse_mode": "HTML",
                                          "link_preview_options": {"is_disabled": True}})
            st["list_msg_id"] = msg["message_id"]
            save_state(st)
            tg_call("pinChatMessage", {"chat_id": chat, "message_id": msg["message_id"], "disable_notification": True})
    except Rejected as err:
        if "not modified" not in str(err):
            print("Тізім жаңармады:", err)
    except Exception as err:
        print("Тізім жаңармады:", repr(err))


def publish(st, rank, photo=None):
    """Арнаға шығарады (құлып ұсталып тұруы керек). 'ok' не 'unknown'; Rejected болса, ештеңе шықпаған."""
    e = st["entries"][str(rank)]
    post = entry_post(rank, e, st["year"])
    if photo and len(re.sub(r"<[^>]+>", "", post)) > 1000:
        raise Rejected("Мәтін сурет жазбасына сыймайды (1024 таңба)")
    prev, e["status"] = e.get("status"), "published"
    save_state(st)                                   # алдымен белгілейміз: пост екі рет шықпауы үшін
    chat = core.need("TELEGRAM_CHANNEL_ID")
    try:
        if photo:
            tg_call("sendPhoto", {"chat_id": chat, "photo": photo, "caption": post, "parse_mode": "HTML"}, 60)
        else:
            tg_call("sendMessage", {"chat_id": chat, "text": post, "parse_mode": "HTML",
                                    "link_preview_options": {"url": e["link"], "prefer_large_media": True,
                                                             "show_above_text": True}})
    except Rejected:
        e["status"] = prev
        save_state(st)
        raise
    except Exception as err:
        print("Байланыс үзілді, пост шықты ма белгісіз:", repr(err))
        return "unknown"
    update_list(st)
    try:
        import threads
        threads.post(post, e["link"])
    except Exception as err:
        print("Threads:", repr(err))
    return "ok"


def draft_keyboard(rank):
    return {"inline_keyboard": [[{"text": "✅ Превьюмен жариялау", "callback_data": f"t:p:{rank}"}],
                                [{"text": "❌ Жарияламау", "callback_data": f"t:x:{rank}"}]]}


def send_draft(st, rank, owner):
    e = st["entries"][str(rank)]
    msg = tg_call("sendMessage", {"chat_id": owner, "text": entry_post(rank, e, st["year"]) + "\n\n" + DRAFT_NOTE,
                                  "parse_mode": "HTML", "link_preview_options": {"is_disabled": True},
                                  "reply_markup": draft_keyboard(rank)})
    e.update(status="draft", draft_msg=msg["message_id"], created=time.time())
    save_state(st)


def close_draft(st, rank, note):
    e = st["entries"][str(rank)]
    try:
        tg_call("editMessageText", {"chat_id": int(os.environ["OWNER_ID"]), "message_id": e["draft_msg"],
                                    "text": entry_post(rank, e, st["year"]) + "\n\n" + note, "parse_mode": "HTML",
                                    "link_preview_options": {"is_disabled": True}, "reply_markup": {"inline_keyboard": []}})
    except Exception as err:
        print("Черновик жабылмады:", repr(err))


def result_note(res, how):
    return f"✅ {how} жарияланды" if res == "ok" else "⚠️ Байланыс үзілді. Арнаны тексеріңіз: пост шыққан болуы мүмкін"


def on_button(data):
    """Жаңалық боты шақырады: data = 't:p:20' не 't:x:20'. Иесіне қайтаратын қысқа жауап."""
    _, act, rank = data.split(":")
    with locked():
        st = load_state()
        e = (st.get("entries") or {}).get(rank)
        if not e or e.get("status") != "draft":
            return "Бұл черновик жабылған"
        if act == "x":
            e["status"] = "skipped"
            save_state(st)
            update_list(st)
            close_draft(st, rank, "❌ Жеке пост шықпады, тізімге қосылды")
            return "Жарияланбады"
        try:
            res = publish(st, rank)
        except Rejected as err:
            return f"Telegram қабылдамады: {err}"[:190]
        close_draft(st, rank, result_note(res, "Превьюмен"))
        return "Жарияланды"


def on_photo(reply_to, file_id):
    """Иесі черновикке сурет жіберді. Top 20 черновигі болмаса, None."""
    with locked():
        st = load_state()
        for rank, e in (st.get("entries") or {}).items():
            if e.get("draft_msg") == reply_to:
                if e.get("status") != "draft":
                    return "Бұл черновик жабылған, пост бұрын шыққан."
                try:
                    res = publish(st, rank, photo=file_id)
                except Rejected as err:
                    return f"⚠️ Telegram қабылдамады, черновик орнында: {err}"[:500]
                close_draft(st, rank, result_note(res, "Суретпен"))
                return "✅ Суретпен жарияланды" if res == "ok" else result_note(res, "")
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rss-file", help="тест үшін RSS орнына жергілікті файл")
    args = ap.parse_args()
    core.load_env(core.ENV_FILE)
    year = season_year()

    if args.rss_file:
        items = [{"title": t, "link": l, "guid": g} for t, l, g in json.loads(Path(args.rss_file).read_text())]
    else:
        items = fetch_rss()

    with locked():
        st = load_state(year)
        new = []
        for it in items:
            if it["guid"] in st["seen"]:
                continue
            p = parse_title(it["title"], year)
            if p and str(p[0]) not in st["entries"]:
                new.append((p[0], {"name": p[1], "team": None, "link": it["link"]}, it["guid"]))
        new.sort(key=lambda x: -x[0])

        if args.dry_run:
            for rank, e, _ in new:
                e["team"] = team_for(e["name"])
                st["entries"][str(rank)] = e
                print(entry_post(rank, e, year), "\n---")
            print(list_post(st["entries"], year) if new else "Жаңа Top 20 жазбасы жоқ.")
            return

        owner = os.environ.get("OWNER_ID")
        for rank, e, guid in new:
            e["team"] = team_for(e["name"])
            st["entries"][str(rank)] = e
            st["seen"].append(guid)
            save_state(st)
            if owner:
                try:
                    send_draft(st, rank, int(owner))
                    print(f"#{rank} черновигі иесіне жіберілді")
                    continue
                except Exception as err:
                    print("Черновик жіберілмеді, бірден жариялаймын:", repr(err))
            print(f"#{rank}:", publish(st, rank))

        now = time.time()
        for rank, e in list(st["entries"].items()):
            if e.get("status") == "draft" and now - e.get("created", now) >= FALLBACK_MIN * 60:
                res = publish(st, rank)
                close_draft(st, rank, "⏱ Уақыт өтті. " + result_note(res, "Превьюмен"))
                print(f"#{rank} уақыт өтіп, превьюмен:", res)
        if not new:
            print("Жаңа Top 20 жазбасы жоқ.")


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
