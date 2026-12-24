#!/usr/bin/env python3
"""
HLTV RSS -> қазақша черновик -> иесінің жеке чаты -> [Жариялау] -> @alash_news.
Иесі растамай арнаға ештеңе шықпайды. Үздіксіз жұмыс істейді (cs2bot-news.service).
"""
import html
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import cs2_results_bot as core

RSS = "https://www.hltv.org/rss/news"
UA = "Mozilla/5.0 (compatible; AlashCS2Bot/1.0; +https://t.me/alash_news)"
MODEL = os.environ.get("NEWS_MODEL") or "claude-haiku-5-5"
CHECK_EVERY = 600        # RSS-ті тексеру аралығы, секунд
MAX_AGE_H = 24
FIRST_RUN = 5            # бірінші іске қосуда сынаққа алынатын жаңалық саны
DAILY_CALLS = 40         # AI сұрауларының күндік шегі
STATE = core.STATE_DIR / "news_state.json"
SKIP = re.compile(r"top 20 players of|^short news|community voting|^video:|\bpoll\b|fantasy|giveaway", re.I)

PROMPT = """Сен Alash News атты қазақ тіліндегі CS2 Telegram арнасының редакторысың. Саған HLTV жаңалығының тақырыбы мен қысқа сипаттамасы беріледі. Соның негізінде дайын пост жаз.

Фактілер:
- Тек берілген тақырып пен сипаттамадағы фактілерді пайдалан. Өз біліміңнен ештеңе қоспа: есеп, статистика, жас, ел, бұрынғы команда, себеп, болжам.
- Кім кімнен кетті, кім кімді алды деген бағытты шатастырма. Расталмаған ақпарат (Media:, report, set to, in talks) болса, «хабарлануынша» деп анық жаз.
- Ағылшын мәтінін сөзбе-сөз аударма, мағынасын өз сөзіңмен бер.

Пішімі:
- Бірінші жол: тақырып, бір қысқа сөйлем (8 сөзге дейін), не болғаны бірден түсінікті болсын. Нүктесіз.
- Бос жол, сосын 1-2 қысқа сөйлем. Олар тақырыпты қайталамайды: тақырыпта айтылған фактіні басқа сөзбен қайта жазба, тек ЖАҢА деталь қос (кім, қай командаға, неге маңызды). Қосатын жаңа дерек жоқ болса, мәтін тек тақырыптан тұрсын.
- Барлығы 250 таңбадан аспасын. Қысқа болған сайын жақсы. Жалпы сөзбен толтырма.
- Нақты әрі пікір туғызатын сұрақ табылса, соңында қой («Қалай ойлайсыз, ...?»). Табылмаса, фактімен аяқта.
- Ең көбі бір эмодзи. Хэштег, сілтеме, Markdown, дереккөз жолы керек емес: оларды бот өзі қосады.

Тіл:
- Ауызекі, тірі қазақ тілі, газет тілі емес. «Жазғы үзіліс» емес, «жазғы демалыс».
- Ойыншы, команда, турнир атаулары түпнұсқадағыдай жазылады, жалғау дефиспен: Astralis-тен, FURIA-ға, donk-ты.
- Мажор, плей-офф, карта, клатч, құрам, жаттықтырушы сияқты үйреншікті сөздерді қолдан.

Жаңалық арнаға татымаса (highlight жинағы, беттинг, жарнама, жалпы кесте, мазмұны жоқ сұхбат, ірі сахнаға қатысы жоқ ұсақ ауысу), тек бір сөз жаз: SKIP

Жауабыңда посттың өзі не SKIP қана болсын."""


# ---------- күй ----------
def load():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"seen": None, "drafts": {}, "offset": 0, "tries": {}, "day": "", "calls": 0, "warned": ""}


def save(st):
    if st["seen"]:
        st["seen"] = st["seen"][-500:]
    for k in list(st["drafts"])[:-60]:
        del st["drafts"][k]
    st["tries"] = {k: v for k, v in st["tries"].items() if k not in (st["seen"] or [])}
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STATE)


# ---------- Telegram (қайталамайды: пост екі рет шықпауы керек) ----------
class TgRejected(Exception):
    pass


def tg(method, timeout=30, **payload):
    req = urllib.request.Request(f"https://api.telegram.org/bot{core.need('TELEGRAM_BOT_TOKEN')}/{method}",
                                 data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())["result"]
    except urllib.error.HTTPError as e:
        raise TgRejected(f"{method}: HTTP {e.code} {e.read()[:200].decode('utf-8', 'replace')}") from None


def owner():
    return int(core.need("OWNER_ID"))


def say(text, **kw):
    return tg("sendMessage", chat_id=owner(), text=text, **kw)


# ---------- RSS ----------
def fetch_news():
    req = urllib.request.Request(RSS, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml"})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read(3_000_000).decode("utf-8", "replace")
    out = []
    for raw in re.findall(r"<item>(.*?)</item>", body, re.S):
        def tag(t):
            m = re.search(rf"<{t}[^>]*>(.*?)</{t}>", raw, re.S)
            v = re.sub(r"^<!\[CDATA\[|\]\]>$", "", m.group(1).strip()) if m else ""
            return re.sub(r"<[^>]+>", "", html.unescape(v)).strip()
        it = {k: tag(k) for k in ("title", "description", "link", "guid", "pubDate")}
        it["guid"] = it["guid"] or it["link"]
        if it["title"] and it["link"].startswith("https://www.hltv.org/"):
            out.append(it)
    return out


def fresh(it):
    try:
        return datetime.now(timezone.utc) - parsedate_to_datetime(it["pubDate"]) <= timedelta(hours=MAX_AGE_H)
    except (TypeError, ValueError):
        return False


# ---------- Claude ----------
class ApiProblem(Exception):
    pass


def write_post(it, previous=None):
    """Пост мәтіні не None (SKIP)."""
    msg = f"Тақырып: {it['title']}\nСипаттама: {it['description'] or '(жоқ)'}"
    if previous:
        msg += f"\n\nАлдыңғы нұсқа ұнамады. Сол фактілермен басқаша жаз, SKIP деме:\n{previous}"
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", method="POST", headers={
        "x-api-key": core.need("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01", "content-type": "application/json",
    }, data=json.dumps({"model": MODEL, "max_tokens": 4000, "system": PROMPT,
                        "messages": [{"role": "user", "content": msg}]}).encode())
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise ApiProblem(f"HTTP {e.code}: {e.read()[:300].decode('utf-8', 'replace')}") from None
    if res.get("stop_reason") != "end_turn":
        raise ApiProblem(f"жауап аяқталмады: {res.get('stop_reason')}")
    text = "".join(b.get("text", "") for b in res["content"] if b.get("type") == "text").strip()
    if not text:
        raise ApiProblem("бос жауап")
    return None if text.strip(" .*").upper() == "SKIP" else dedupe(text.replace("**", ""))


def dedupe(text):
    """Мәтіннің бірінші сөйлемі тақырыпты қайталаса, оны алып тастайды."""
    head, _, rest = text.strip().partition("\n")
    rest = rest.strip()
    if not rest:
        return head.strip()
    words = lambda t: {w[:5] for w in re.findall(r"\w+", t.lower()) if len(w) > 2}
    m = re.match(r"(.+?[.!?…])(\s+|$)", rest, re.S)
    first = m.group(1) if m else rest
    h, f = words(head), words(first)
    if f and len(h & f) / len(f) >= 0.6:
        rest = rest[len(first):].strip()
    return head.strip() + ("\n\n" + rest if rest else "")


# ---------- черновик ----------
def render(d):
    head, _, rest = d["text"].strip().partition("\n")
    body = f"<b>{html.escape(head.strip())}</b>" + (f"\n\n{html.escape(rest.strip())}" if rest.strip() else "")
    return body + f'\n\nДереккөз: <a href="{html.escape(d["link"])}">HLTV</a>'


def keyboard(i):
    import threads
    row = [{"text": "✅ Жариялау", "callback_data": f"p:{i}"}]
    if threads.load():
        row.append({"text": "✅ + Threads", "callback_data": f"q:{i}"})
    return {"inline_keyboard": [row, [{"text": "❌ Өткізу", "callback_data": f"s:{i}"},
                                      {"text": "🔄 Басқаша жаз", "callback_data": f"r:{i}"}]]}


def opts(d):
    return dict(parse_mode="HTML", link_preview_options={"url": d["link"], "prefer_large_media": True, "show_above_text": True})


def show(d, note=None, i=None):
    """Черновик хабарламасын жаңартады: note болса, батырмасыз."""
    try:
        tg("editMessageText", chat_id=owner(), message_id=d["msg"], text=render(d) + (f"\n\n{note}" if note else ""),
           reply_markup={"inline_keyboard": []} if note else keyboard(i), **opts(d))
    except TgRejected as e:
        if "not modified" not in str(e):
            print("Черновик жаңармады:", e)


def quota(st):
    day = datetime.now(core.LOCAL_TZ).strftime("%Y-%m-%d")
    if st["day"] != day:
        st["day"], st["calls"] = day, 0
    if st["calls"] >= DAILY_CALLS:
        return False
    st["calls"] += 1
    return True


def warn(st, text):
    """Бір ақауды күніне бір-ақ рет хабарлайды."""
    print("АҚАУ:", text)
    key = datetime.now(core.LOCAL_TZ).strftime("%Y-%m-%d") + text[:40]
    if st["warned"] != key:
        st["warned"] = key
        say("⚠️ Жаңалық боты: " + text[:500])


def check_news(st):
    items = fetch_news()
    if st["seen"] is None:                       # бірінші рет: соңғы бірнешеуі ғана сынаққа
        cand = [i for i in items if not SKIP.search(i["title"])][:FIRST_RUN]
        keep = {i["guid"] for i in cand}
        st["seen"] = [i["guid"] for i in items if i["guid"] not in keep]
        save(st)
        todo = cand[::-1]
    else:
        todo = [i for i in items if i["guid"] not in st["seen"]][::-1]
        for i in [x for x in todo if SKIP.search(x["title"]) or not fresh(x)]:
            st["seen"].append(i["guid"])
            todo.remove(i)
    n = 0
    for it in todo:
        g = it["guid"]
        if not quota(st):
            warn(st, "AI сұрауларының күндік шегі бітті, ертең жалғасады.")
            break
        st["tries"][g] = st["tries"].get(g, 0) + 1
        try:
            text = write_post(it)
        except ApiProblem as e:
            if str(e).startswith("HTTP"):         # API/баланс ақауы: жаңалық кінәлі емес, кейін қайталанады
                st["tries"][g] = 0
            if st["tries"][g] >= 3:
                st["seen"].append(g)
            save(st)
            warn(st, f"Claude API: {e}")
            break
        if text:
            i = secrets.token_hex(4)
            d = {"text": text, "link": it["link"], "title": it["title"], "description": it["description"]}
            night = datetime.now(core.LOCAL_TZ).hour < 8
            d["msg"] = say(render(d), reply_markup=keyboard(i), disable_notification=night, **opts(d))["message_id"]
            st["drafts"][i] = d
            n += 1
        else:
            print("Өткізілді:", it["title"])
        st["seen"].append(g)
        save(st)
    save(st)
    print(f"{datetime.now():%m-%d %H:%M} жаңа: {len(todo)}, черновик: {n}", flush=True)
    return n


# ---------- батырмалар мен хабарламалар ----------
def on_button(st, q):
    if q["from"]["id"] != owner():
        return
    if (q.get("data") or "").startswith("t:"):
        import hltv_top20
        try:
            reply = hltv_top20.on_button(q["data"])
        except Exception as e:
            reply = "Қате шықты"
            say(f"⚠️ Top 20: {e!r}"[:500])
        try:
            tg("answerCallbackQuery", callback_query_id=q["id"], text=reply)
        except (TgRejected, OSError):
            pass
        return
    act, _, i = (q.get("data") or "").partition(":")
    d = st["drafts"].get(i)
    reply = "Бұл черновик жабылған"
    if d and act == "s":
        del st["drafts"][i]
        save(st)
        show(d, "❌ Өткізілді")
        reply = "Өткізілді"
    elif d and act in ("p", "q"):
        del st["drafts"][i]                      # алдымен жабамыз: екі рет басылса да бір-ақ пост
        save(st)
        try:
            tg("sendMessage", chat_id=core.need("TELEGRAM_CHANNEL_ID"), text=render(d), **opts(d))
            show(d, "✅ Арнаға жарияланды" + (" · Threads-ке жіберілуде..." if act == "q" else ""))
            reply = "Жарияланды"
            if act == "q":
                try:
                    tg("answerCallbackQuery", callback_query_id=q["id"], text=reply)
                except (TgRejected, OSError):
                    pass
                import threads
                ok = threads.post(render(d), d["link"])
                show(d, "✅ Арнаға жарияланды · " + ("Threads ✅" if ok else "Threads ❌ (себебі жеке хабарда)"))
                return
        except TgRejected as e:
            st["drafts"][i] = d
            save(st)
            say(f"⚠️ Telegram постты қабылдамады, черновик орнында: {e}")
            reply = "Жарияланбады"
        except (OSError, ValueError):
            show(d, "⚠️ Байланыс үзілді. Арнаны тексеріңіз: пост шығып кеткен болуы мүмкін")
            reply = "Арнаны тексеріңіз"
    elif d and act == "r":
        try:
            tg("answerCallbackQuery", callback_query_id=q["id"], text="Қайта жазып жатырмын...")
        except (TgRejected, OSError):
            pass
        if not quota(st):
            say("AI сұрауларының күндік шегі бітті.")
            return
        try:
            d["text"] = write_post(d, previous=d["text"]) or d["text"]
            save(st)
            show(d, i=i)
        except ApiProblem as e:
            say(f"⚠️ Claude API: {e}"[:500])
        return
    try:
        tg("answerCallbackQuery", callback_query_id=q["id"], text=reply)
    except (TgRejected, OSError):
        pass


def on_message(st, m):
    if m["chat"]["type"] != "private" or m["from"]["id"] != owner():
        return
    text = (m.get("text") or "").strip()
    target = (m.get("reply_to_message") or {}).get("message_id")
    doc = m.get("document") or {}
    if m.get("photo") or (doc.get("mime_type") or "").startswith("image/"):
        if not m.get("photo"):
            say("Суретті файл емес, кәдімгі сурет (Photo) ретінде жіберіңіз.")
            return
        import hltv_top20
        res = hltv_top20.on_photo(target, m["photo"][-1]["file_id"]) if target else None
        say(res or "Суретті Top 20 черновигіне жауап (reply) етіп жіберіңіз.")
        return
    if target and text:
        for i, d in st["drafts"].items():
            if d["msg"] == target:
                d["text"] = text[:3000]
                save(st)
                show(d, i=i)
                say("✏️ Черновик сіздің мәтініңізге ауысты. Енді «Жариялау» басыңыз.")
                return
        say("Бұл черновик жабылған.")
    elif text == "/news":
        say("Тексеріп жатырмын...")
        if not check_news(st):
            say("Жаңа черновик жоқ.")
    elif text == "/preview":
        import preview_cards
        preview_cards.send(owner())
    elif text in ("/start", "/help"):
        say("/news: жаңалықтарды қазір тексеру\n/preview: карточка үлгілері\n\n"
            "Черновикті өзгерту үшін соған жауап (reply) етіп өз мәтініңізді жазыңыз.")


def main():
    st, last = load(), 0.0
    print("Жаңалық боты іске қосылды, модель:", MODEL, flush=True)
    while True:
        if time.monotonic() - last >= CHECK_EVERY or last == 0:
            last = time.monotonic()
            try:
                check_news(st)
            except Exception as e:                # RSS не желі ақауы: келесі айналымда қайталанады
                print("Тексеру сәтсіз:", repr(e), flush=True)
        try:
            ups = poll(st["offset"])
        except Exception as e:
            print("getUpdates:", repr(e), flush=True)
            time.sleep(10)
            continue
        for u in ups:
            st["offset"] = u["update_id"] + 1
            save(st)
            try:
                if "callback_query" in u:
                    on_button(st, u["callback_query"])
                elif "message" in u:
                    on_message(st, u["message"])
            except Exception as e:
                print("Өңдеу қатесі:", repr(e), flush=True)


def poll(offset, wait=50):
    req = urllib.request.Request(f"https://api.telegram.org/bot{core.need('TELEGRAM_BOT_TOKEN')}/getUpdates",
                                 data=json.dumps({"offset": offset, "timeout": wait, "allowed_updates": ["message", "callback_query"]}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=wait + 15) as r:
        return json.loads(r.read())["result"]


def pair(code):
    """Ботқа дәл осы кодты жазған адамды иесі деп таниды. stdout-қа тек ID шығады."""
    end, offset = time.time() + 300, 0
    while time.time() < end:
        for u in poll(offset, 20):
            offset = u["update_id"] + 1
            m = u.get("message") or {}
            if (m.get("text") or "").strip() == code and m["chat"]["type"] == "private":
                poll(offset, 0)
                print(m["from"]["id"])
                return
    sys.exit("Код 5 минут ішінде келмеді.")


if __name__ == "__main__":
    core.load_env(core.ENV_FILE)
    if len(sys.argv) == 3 and sys.argv[1] == "--pair":
        pair(sys.argv[2])
    else:
        main()
