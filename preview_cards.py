#!/usr/bin/env python3
"""Карточкаларды арнаға емес, ботқа /preview деп жазған адамның жеке чатына жібереді."""
import urllib.parse
from datetime import datetime

import cs2_results_bot as core

core.load_env(core.ENV_FILE)
bot = core.need("TELEGRAM_BOT_TOKEN")
ups = core.http_json(f"https://api.telegram.org/bot{bot}/getUpdates")["result"]
chats = [u["message"]["chat"]["id"] for u in ups
         if (u.get("message") or {}).get("text") == "/preview" and u["message"]["chat"]["type"] == "private"]
if not chats:
    raise SystemExit("Алдымен Telegram-да @Alash_CS2_Bot-қа /preview деп жазыңыз, сосын қайталаңыз.")
chat = str(chats[-1])
q = urllib.parse.urlencode({"search[name]": "FURIA", "sort": "-begin_at", "per_page": 100})
ms = core.http_json(f"https://api.pandascore.co/csgo/matches/past?{q}",
                    headers={"Authorization": f"Bearer {core.need('PANDASCORE_TOKEN')}", "Accept": "application/json"})
ms = [m for m in ms if core.match_tier(m) == "s" and m.get("status") == "finished" and len(m.get("opponents") or []) == 2]
if not ms:
    raise SystemExit("Мысалға лайық матч табылмады.")
core.send_card(bot, chat, lambda: core.result_png(ms[0]), "ҮЛГІ\n" + core.build_post(ms[0]))
day = sorted(ms[:5], key=lambda m: m["begin_at"])
core.send_card(bot, chat, lambda: core.today_png(day, datetime.now(core.LOCAL_TZ)), "ҮЛГІ: ескі матчтар, кесте емес")
print("✅ Екі үлгі жеке чатыңызға жіберілді.")
