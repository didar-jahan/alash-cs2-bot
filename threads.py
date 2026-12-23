#!/usr/bin/env python3
"""
Threads (Alash Esports) жариялауы. Баптау: cs2bot threads.
threads.json болмаса, барлық функция ештеңе істемейді: Telegram бұрынғыдай жұмыс істей береді.
"""
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import cs2_results_bot as core

API = "https://graph.threads.com"
STATE = core.STATE_DIR / "threads.json"
LIMIT = 500


def load():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def save(st):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(STATE)


def call(path, params, post=False, timeout=60):
    data = urllib.parse.urlencode(params).encode()
    url = f"{API}{path}" if post else f"{API}{path}?{data.decode()}"
    req = urllib.request.Request(url, data=data if post else None, method="POST" if post else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read()[:300].decode("utf-8", "replace")
        raise RuntimeError(f"Threads HTTP {e.code}: {body}") from None


def size(text):
    """Threads эмодзиді UTF-8 байтымен санайды."""
    return sum(len(ch.encode()) if ord(ch) >= 0x2190 else 1 for ch in text)


def plain(html_text):
    t = re.sub(r"<[^>]+>", "", html_text)
    return html.unescape(t).strip()


def fit(text):
    if size(text) <= LIMIT:
        return text
    while text and size(text + "…") > LIMIT:
        text = text[:-1]
    return text.rstrip() + "…"


def notify(st, msg):
    """Иесіне күніне бір рет хабар (OWNER_ID болса)."""
    print("Threads:", msg, flush=True)
    owner = os.environ.get("OWNER_ID")
    key = time.strftime("%Y-%m-%d") + msg[:40]
    if not owner or st.get("warned") == key:
        return
    st["warned"] = key
    save(st)
    try:
        core.send_telegram(core.need("TELEGRAM_BOT_TOKEN"), owner, html.escape("⚠️ Threads: " + msg)[:900])
    except Exception:
        pass


def maybe_refresh(st, force=False):
    if not force and time.time() - st.get("refreshed", 0) < 7 * 86400:
        return
    try:
        res = call("/refresh_access_token", {"grant_type": "th_refresh_token", "access_token": st["token"]})
        st["token"], st["refreshed"] = res["access_token"], time.time()
        save(st)
        print("Threads токені жаңартылды", flush=True)
    except Exception as e:
        if time.time() - st.get("refreshed", 0) > 40 * 86400:
            notify(st, f"токен жаңармады, {e}")


def post(html_text, link=None):
    """Пост жариялайды. Threads қосылмаса не қате болса, Telegram-ға әсер етпейді."""
    st = load()
    if not st:
        return None
    try:
        maybe_refresh(st)
        text = fit(plain(html_text))
        p = {"media_type": "TEXT", "text": text, "access_token": st["token"]}
        if link:
            p["link_attachment"] = link
        cid = call(f"/v1.0/{st['user_id']}/threads", p, post=True)["id"]
        time.sleep(30)                                  # Meta құжаты: жарияламас бұрын ~30 с күту
        res = call(f"/v1.0/{st['user_id']}/threads_publish",
                   {"creation_id": cid, "access_token": st["token"]}, post=True)
        print("Threads: жарияланды", res.get("id"), flush=True)
        return res.get("id")
    except Exception as e:
        notify(st, f"пост шықпады: {e}")
        return None


def setup():
    """cs2bot threads: TH_TOKEN, TH_SECRET (міндетті емес) орта айнымалыларынан."""
    token, secret = os.environ.get("TH_TOKEN", "").strip(), os.environ.get("TH_SECRET", "").strip()
    if secret:
        try:
            token = call("/access_token", {"grant_type": "th_exchange_token", "client_secret": secret,
                                           "access_token": token})["access_token"]
            print("✅ Ұзақ мерзімді токенге (60 күн) ауыстырылды")
        except RuntimeError as e:
            print("ℹ️ Ауыстыру керек болмады не сәтсіз:", str(e)[:150])
    me = call("/v1.0/me", {"fields": "id,username", "access_token": token})
    save({"token": token, "user_id": me["id"], "username": me.get("username"), "refreshed": time.time() - 6 * 86400})
    print(f"✅ Threads қосылды: @{me.get('username')}")
    print("Бұл Alash Esports аккаунты болмаса: cs2bot threads-off")


if __name__ == "__main__":
    core.load_env(core.ENV_FILE)
    if sys.argv[1:] == ["--setup"]:
        try:
            setup()
        except Exception as e:
            sys.exit(f"❌ {e}")
    elif sys.argv[1:] == ["--refresh"]:
        st = load()
        if st:
            maybe_refresh(st)
