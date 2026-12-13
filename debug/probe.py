import json, os, urllib.request, urllib.error
T = os.environ["PANDASCORE_TOKEN"]
def get(path):
    req = urllib.request.Request("https://api.pandascore.co" + path, headers={"Authorization": f"Bearer {T}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:300]
out = {}
st, ms = get("/csgo/matches/past?per_page=100&sort=-begin_at")
s = [m for m in ms if ((m.get("tournament") or {}).get("tier")) == "s"] if st == 200 else []
m = s[0] if s else ms[0]
out["match_keys"] = sorted(m.keys())
out["match_sample"] = {k: m.get(k) for k in ["id","name","games","results","winner_id","number_of_games","detailed_stats","live","streams_list"]}
mid = m["id"]
gid = (m.get("games") or [{}])[0].get("id")
for p in [f"/csgo/matches/{mid}", f"/csgo/games/{gid}", f"/csgo/matches/{mid}/players/stats",
          f"/csgo/matches/{mid}/teams/stats", f"/matches/{mid}", f"/csgo/games/{gid}/rounds",
          "/csgo/matches/running?per_page=5", "/csgo/maps?per_page=3"]:
    st2, body = get(p)
    out[p] = {"status": st2, "body": body if st2 != 200 else (body if len(json.dumps(body)) < 4000 else json.dumps(body)[:4000])}
os.makedirs("debug", exist_ok=True)
json.dump(out, open("debug/probe_out.json", "w"), ensure_ascii=False, indent=1, default=str)
