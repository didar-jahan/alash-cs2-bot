#!/usr/bin/env python3
"""
CS2 матч нәтижелерін Telegram арнаға жариялайтын бот.
Деректер: PandaScore (тегін Fixtures жоспары). Тек tier S турнирлер.

Іске қосу (бір рет тексеру, ештеңе жарияламайды):
    python3 cs2_results_bot.py --dry-run
Қалыпты жұмыс (cron әр 10 минут сайын шақырады):
    python3 cs2_results_bot.py

Тек Python стандартты кітапханасы — pip керек емес.
"""
import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATE_DIR = Path(os.environ.get("CS2BOT_STATE_DIR") or BASE_DIR)   # серверде: /var/lib/cs2bot
STATE_FILE = STATE_DIR / "posted.json"
ENV_FILE = BASE_DIR / "settings.txt"

ALLOWED_TIERS = {"s"}          # керек болса: {"s", "a"}
MAX_AGE_HOURS = 12             # одан ескі матчтарды жарияламаймыз
PER_PAGE = 100
MAX_PAGES = 10


# ---------- config ----------
def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def need(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if not val:
        sys.exit(f"Қате: settings.txt файлында {name} жоқ")
    return val


# ---------- http ----------
def http_json(url: str, headers=None, data=None, retries: int = 3):
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers = {**(headers or {}), "Content-Type": "application/json"}
    req = urllib.request.Request(url, data=body, headers=headers or {})
    last_err = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            # 429 — лимит, күтеміз; 4xx басқалары — қайталаудың мәні жоқ
            if e.code == 429 or e.code >= 500:
                last_err = f"HTTP {e.code}: {detail}"
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(f"HTTP {e.code}: {detail}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = str(e)
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"Сұрау сәтсіз: {last_err}")


# ---------- PandaScore ----------
def fetch_past_matches(token: str) -> list:
    """Соңғы MAX_AGE_HOURS ішіндегі барлық аяқталған матчтар (бірнеше бет)."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=MAX_AGE_HOURS)
    out = []
    for page in range(1, MAX_PAGES + 1):
        params = urllib.parse.urlencode({
            "per_page": PER_PAGE,
            "page": page,
            "sort": "-begin_at",
            "filter[status]": "finished",
        })
        url = f"https://api.pandascore.co/csgo/matches/past?{params}"
        batch = http_json(url, headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        })
        out.extend(batch)
        if len(batch) < PER_PAGE:
            break
        last = parse_time(batch[-1].get("begin_at"))
        if last and last < cutoff:
            break
    return out


def match_tier(m: dict) -> str:
    t = (m.get("tournament") or {}).get("tier") or (m.get("serie") or {}).get("tier") or ""
    return str(t).lower()


def parse_time(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def is_fresh(m: dict) -> bool:
    t = parse_time(m.get("end_at")) or parse_time(m.get("begin_at"))
    if t is None:
        return False
    return datetime.now(timezone.utc) - t <= timedelta(hours=MAX_AGE_HOURS)


# ---------- пост мәтіні ----------
def team_name(opp: dict) -> str:
    o = opp.get("opponent") or {}
    return o.get("name") or o.get("acronym") or "TBD"


def build_post(m: dict):
    opps = m.get("opponents") or []
    if len(opps) != 2:
        return None
    teams = []
    scores = {r.get("team_id"): r.get("score", 0) for r in (m.get("results") or [])}
    for o in opps:
        op = o.get("opponent") or {}
        teams.append((op.get("id"), team_name(o), scores.get(op.get("id"), 0)))
    # жеңімпаз бірінші тұрады
    winner_id = m.get("winner_id")
    if teams[1][0] == winner_id or (winner_id is None and teams[1][2] > teams[0][2]):
        teams.reverse()
    (_, n1, s1), (_, n2, s2) = teams

    league = (m.get("league") or {}).get("name") or ""
    serie = (m.get("serie") or {}).get("full_name") or (m.get("serie") or {}).get("name") or ""
    stage = (m.get("tournament") or {}).get("name") or ""
    event = " ".join(x for x in [league, serie] if x).strip()
    event_line = event + (f" · {stage}" if stage else "")

    bo = m.get("number_of_games")
    lines = [
        f"{html.escape(n1)} {s1}:{s2} {html.escape(n2)}",
        f"🏆 {html.escape(event_line)}" if event_line else None,
        f"🎮 BO{bo}" if bo else None,
    ]
    if m.get("forfeit"):
        lines.append("⚠️ Техникалық жеңіс")
    return "\n".join(x for x in lines if x is not None)


# ---------- Telegram ----------
def send_telegram(bot_token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    res = http_json(url, data={
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    })
    if not res.get("ok"):
        raise RuntimeError(f"Telegram қатесі: {res}")


def send_photo(bot_token: str, chat_id: str, png: bytes, caption: str) -> None:
    b = "alash" + os.urandom(12).hex()
    body = b"".join(
        f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        for k, v in (("chat_id", chat_id), ("caption", caption), ("parse_mode", "HTML")))
    body += (f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="card.png"\r\n'
             "Content-Type: image/png\r\n\r\n").encode() + png + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{bot_token}/sendPhoto", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.loads(r.read())
    if not res.get("ok"):
        raise RuntimeError(f"Telegram sendPhoto: {res}")


def send_card(bot_token: str, chat_id: str, make_png, text: str) -> None:
    """Карточка + мәтін. Сурет жасалмаса не Telegram оны қабылдамаса, тек мәтін жіберіледі."""
    png = None
    if len(re.sub(r"<[^>]+>", "", text)) <= 1000:      # caption шегі 1024
        try:
            png = make_png()
        except Exception as e:
            print("Карточка жасалмады:", repr(e))
    if png:
        try:
            return send_photo(bot_token, chat_id, png, text)
        except urllib.error.HTTPError as e:             # Telegram анық бас тартты
            print("Сурет қабылданбады:", e.code, e.read()[:200])
        except (urllib.error.URLError, TimeoutError) as e:
            raise RuntimeError(f"Telegram байланысы үзілді: {e}") from None   # келесі тексеруде қайталанады
    send_telegram(bot_token, chat_id, text)


def to_threads(html_text, link=None):
    try:
        import threads
        threads.post(html_text, link)
    except Exception as e:
        print("Threads:", repr(e))


def event_of(m: dict) -> str:
    serie = m.get("serie") or {}
    return " ".join(x for x in ((m.get("league") or {}).get("name"),
                                serie.get("full_name") or serie.get("name")) if x)


def result_png(m: dict) -> bytes:
    import cards
    scores = {r.get("team_id"): r.get("score", 0) for r in (m.get("results") or [])}
    t = [(o["opponent"], scores.get(o["opponent"]["id"], 0)) for o in m["opponents"]]
    w = m.get("winner_id")
    if t[1][0]["id"] == w or (w is None and t[1][1] > t[0][1]):
        t.reverse()
    (a, sa), (b, sb) = t
    return cards.result_card(a["name"], sa, b["name"], sb, event_of(m), (m.get("tournament") or {}).get("name") or "",
                             m.get("number_of_games"), cards.fetch_logo(a.get("image_url")), cards.fetch_logo(b.get("image_url")))


def short_name(o: dict) -> str:
    """Кесте карточкасына: ұзақ атаудың орнына қысқартуы (Natus Vincere -> NAVI)."""
    n = o.get("name") or "TBD"
    return o["acronym"] if len(n) > 10 and o.get("acronym") else n


def today_png(matches: list, now_local: datetime) -> bytes:
    import cards
    rows, logos = [], {}
    for m in matches:
        ops = [(o.get("opponent") or {}) for o in (m.get("opponents") or [])][:2]
        ops += [{}] * (2 - len(ops))
        if len(rows) < cards.MAX_ROWS:
            for o in ops:
                u = o.get("image_url")
                if u and u not in logos:
                    logos[u] = cards.fetch_logo(u)
        rows.append((parse_time(m["begin_at"]).astimezone(LOCAL_TZ).strftime("%H:%M"),
                     *(short_name(o) for o in ops), m.get("number_of_games"),
                     *(logos.get(o.get("image_url")) for o in ops)))
    events = {event_of(m) for m in matches}
    return cards.today_card(f"{now_local.day} {KZ_MONTHS[now_local.month - 1]}",
                            events.pop() if len(events) == 1 else f"{len(events)} турнир", rows)


# ---------- state ----------
def load_state():
    if STATE_FILE.exists():
        return set(json.loads(STATE_FILE.read_text(encoding="utf-8")))
    return None  # бірінші іске қосу


def save_state(ids: set) -> None:
    keep = sorted(ids)[-2000:]  # файл шексіз өспесін
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(keep), encoding="utf-8")
    tmp.replace(STATE_FILE)



# ---------- Бүгінгі матчтар ----------
LOCAL_TZ = timezone(timedelta(hours=5))   # Қызылорда
TODAY_STATE = STATE_DIR / "today_posted.txt"
KZ_MONTHS = ["қаңтар", "ақпан", "наурыз", "сәуір", "мамыр", "маусым", "шілде",
             "тамыз", "қыркүйек", "қазан", "қараша", "желтоқсан"]


def fetch_upcoming(token: str, until: datetime) -> list:
    out = []
    for page in range(1, MAX_PAGES + 1):
        params = urllib.parse.urlencode({"per_page": PER_PAGE, "page": page, "sort": "begin_at"})
        batch = http_json(f"https://api.pandascore.co/csgo/matches/upcoming?{params}", headers={
            "Authorization": f"Bearer {token}", "Accept": "application/json"})
        out.extend(batch)
        if len(batch) < PER_PAGE:
            break
        last = parse_time(batch[-1].get("begin_at"))
        if last and last > until:
            break
    return out


def build_today_post(matches: list, now_local: datetime):
    groups = {}
    for m in matches:
        opps = m.get("opponents") or []
        a = team_name(opps[0]) if len(opps) > 0 else "TBD"
        b = team_name(opps[1]) if len(opps) > 1 else "TBD"
        t = parse_time(m.get("begin_at")).astimezone(LOCAL_TZ)
        hhmm = t.strftime("%H:%M")
        if t.date() != now_local.date():
            hhmm += " (ертең)"
        bo = m.get("number_of_games")
        league = (m.get("league") or {}).get("name") or ""
        serie = (m.get("serie") or {}).get("full_name") or ""
        event = " ".join(x for x in [league, serie] if x) or "Турнир"
        line = f"{hhmm} — {html.escape(a)} vs {html.escape(b)}" + (f" (BO{bo})" if bo else "")
        groups.setdefault(event, []).append(line)
    head = f"📅 Бүгінгі матчтар · {now_local.day} {KZ_MONTHS[now_local.month - 1]}"
    parts = [head]
    for event, lines in groups.items():
        parts.append("")
        parts.append(f"🏆 {html.escape(event)}")
        parts.extend(lines)
    return "\n".join(parts)


def run_today(args) -> None:
    ps_token = need("PANDASCORE_TOKEN")
    now_local = datetime.now(LOCAL_TZ)
    today_str = now_local.strftime("%Y-%m-%d")
    if not args.dry_run and TODAY_STATE.exists() and TODAY_STATE.read_text().strip() == today_str:
        print("Бүгінгі кесте бұрын жарияланған.")
        return
    # Бүгін қазірден бастап ертең таңғы 05:00-ге дейін
    until = (now_local + timedelta(days=1)).replace(hour=5, minute=0, second=0, microsecond=0)
    now_utc = datetime.now(timezone.utc)
    ms = [m for m in fetch_upcoming(ps_token, until.astimezone(timezone.utc))
          if match_tier(m) in ALLOWED_TIERS
          and parse_time(m.get("begin_at"))
          and now_utc - timedelta(hours=1) <= parse_time(m.get("begin_at")) <= until]
    ms.sort(key=lambda m: m.get("begin_at"))
    if not args.dry_run:
        try:
            import threads
            st = threads.load()
            if st:
                threads.maybe_refresh(st)
        except Exception as e:
            print("Threads refresh:", repr(e))
    if not ms:
        print("Бүгін tier S матчтары жоқ — пост жоқ.")
        return
    post = build_today_post(ms, now_local)
    if args.dry_run:
        print(post)
        return
    send_card(need("TELEGRAM_BOT_TOKEN"), need("TELEGRAM_CHANNEL_ID"), lambda: today_png(ms, now_local), post)
    to_threads(post)
    TODAY_STATE.write_text(today_str)
    print(f"Бүгінгі кесте жарияланды: {len(ms)} матч")



# ---------- Әр картадан кейінгі есеп (тек running матчтар) ----------
MAPS_STATE = STATE_DIR / "maps_posted.json"


def run_maps(ps_token: str, bot_token: str, chat_id: str, dry: bool = False) -> int:
    ms = http_json("https://api.pandascore.co/csgo/matches/running?per_page=100", headers={
        "Authorization": f"Bearer {ps_token}", "Accept": "application/json"})
    done = set(json.loads(MAPS_STATE.read_text())) if MAPS_STATE.exists() else set()
    sent = 0
    for m in ms:
        if match_tier(m) not in ALLOWED_TIERS:
            continue
        opps = m.get("opponents") or []
        if len(opps) != 2:
            continue
        finished = sorted([g for g in (m.get("games") or []) if g.get("finished") and g.get("winner")],
                          key=lambda g: g.get("position") or 0)
        if not finished:
            continue
        keys = [f"{m['id']}:{g.get('position')}" for g in finished]
        if all(k in done for k in keys):
            continue
        last = finished[-1]
        ids = [(o.get("opponent") or {}).get("id") for o in opps]
        names = [team_name(o) for o in opps]
        wins = [sum(1 for g in finished if (g.get("winner") or {}).get("id") == i) for i in ids]
        win_name = names[ids.index(last["winner"]["id"])] if last["winner"]["id"] in ids else "?"
        if wins[1] > wins[0]:
            names.reverse(); wins.reverse()
        league = (m.get("league") or {}).get("name") or ""
        serie = (m.get("serie") or {}).get("full_name") or ""
        stage = (m.get("tournament") or {}).get("name") or ""
        event = " ".join(x for x in [league, serie] if x) + (f" · {stage}" if stage else "")
        post = "\n".join([
            f"{html.escape(names[0])} {wins[0]}:{wins[1]} {html.escape(names[1])}",
            f"🗺 {last.get('position')}-карта — {html.escape(win_name)}",
            f"🏆 {html.escape(event)}",
        ])
        if dry:
            print(post, "\n---")
        else:
            send_telegram(bot_token, chat_id, post)
            to_threads(post)
            sent += 1
        done.update(keys)
    if not dry:
        MAPS_STATE.write_text(json.dumps(sorted(done)[-500:]))
    return sent


# ---------- main ----------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="жарияламай, тек экранға шығару")
    ap.add_argument("--post-existing", action="store_true",
                    help="бірінші іске қосуда соңғы матчтарды да жариялау")
    ap.add_argument("--today", action="store_true", help="бүгінгі матчтар кестесін жариялау")
    args = ap.parse_args()

    load_env(ENV_FILE)
    if args.today:
        run_today(args)
        return
    ps_token = need("PANDASCORE_TOKEN")

    matches = fetch_past_matches(ps_token)
    candidates = [m for m in matches
                  if m.get("status") == "finished"
                  and match_tier(m) in ALLOWED_TIERS
                  and is_fresh(m)]
    candidates.sort(key=lambda m: m.get("end_at") or m.get("begin_at") or "")

    if args.dry_run:
        print(f"Барлығы {len(matches)} матч, tier S және жаңа: {len(candidates)}\n")
        for m in candidates:
            post = build_post(m)
            if post:
                print(post, "\n" + "-" * 30)
        return

    bot_token = need("TELEGRAM_BOT_TOKEN")
    chat_id = need("TELEGRAM_CHANNEL_ID")

    posted = load_state()
    if posted is None and not args.post_existing:
        # Бірінші рет: арнаны ескі матчтармен толтырмау үшін тек белгілеп қоямыз
        save_state({m["id"] for m in matches})
        print(f"Бірінші іске қосу: {len(matches)} матч белгіленді, жарияланған жоқ.")
        return
    posted = posted or set()

    sent = 0
    if os.environ.get("MAP_UPDATES") == "1":
        try:
            sent += run_maps(ps_token, bot_token, chat_id)
        except Exception as e:
            print("maps error:", e)
    for m in candidates:
        if m["id"] in posted:
            continue
        post = build_post(m)
        if post:
            send_card(bot_token, chat_id, lambda m=m: result_png(m), post)
            to_threads(post)
            sent += 1
            time.sleep(3)
        posted.add(m["id"])
        save_state(posted)  # әр посттан кейін — қайталанбас үшін
    print(f"{datetime.now():%Y-%m-%d %H:%M} — жарияланды: {sent}")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        sys.exit(str(e))
