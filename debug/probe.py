import urllib.request, json, os, re
out = {}
for url in ["https://www.hltv.org/rss/news"]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; AlashCS2Bot/1.0; +https://t.me/alash_news)"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode("utf-8", "replace")
            out[url] = {"status": r.status, "titles": re.findall(r"<title>(.*?)</title>", body)[:30],
                        "sample_item": body[body.find("<item>"):body.find("</item>")+7][:1500]}
    except Exception as e:
        out[url] = {"error": str(e)[:300]}
# PandaScore player search
T = os.environ["PANDASCORE_TOKEN"]
for q in ["b1t", "ZywOo"]:
    req = urllib.request.Request(f"https://api.pandascore.co/csgo/players?search[name]={q}&per_page=3", headers={"Authorization": f"Bearer {T}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.loads(r.read())
            out["player_"+q] = [{"name": p.get("name"), "team": (p.get("current_team") or {}).get("name"), "acr": (p.get("current_team") or {}).get("acronym")} for p in d]
    except Exception as e:
        out["player_"+q] = str(e)[:200]
os.makedirs("debug", exist_ok=True)
json.dump(out, open("debug/probe_out.json", "w"), ensure_ascii=False, indent=1)
