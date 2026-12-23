#!/usr/bin/env bash
# Alash CS2 bot: Ubuntu 22.04/24.04 серверіне орнату. Посттарды бастамайды: ол үшін «cs2bot start».
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "root болып іске қосыңыз: sudo -i"; exit 1; }
REPO=https://github.com/didar-jahan/alash-cs2-bot
UA="Mozilla/5.0 (compatible; AlashCS2Bot/1.0; +https://t.me/alash_news)"

echo "== 1/4 Байланысты тексеру =="
code() { curl -4 -s -o /dev/null -m 20 -w '%{http_code}' "$@" || true; }
bad=0
for t in "PandaScore https://api.pandascore.co/" "Telegram https://api.telegram.org/" "GitHub https://github.com/"; do
  c=$(code "${t#* }"); if [ "$c" = 000 ]; then echo "❌ ${t%% *}: ашылмады"; bad=1; else echo "✅ ${t%% *}"; fi
done
[ $bad = 0 ] || { echo "Интернет/IPv4 мәселесі бар. Осы экранды Claude-қа көрсетіңіз."; exit 1; }
c=$(code -A "$UA" https://www.hltv.org/rss/news)
[ "$c" = 200 ] && echo "✅ HLTV RSS" || echo "⚠️  HLTV RSS: HTTP $c (Top 20 жұмыс істемеуі мүмкін, қалғаны жұмыс істейді)"

echo "== 2/4 Бағдарламалар =="
export DEBIAN_FRONTEND=noninteractive
PK="git curl python3 python3-pil tzdata ca-certificates"
if dpkg -s $PK >/dev/null 2>&1; then echo "✅ Бәрі бұрын орнатылған"
else
  echo "Ubuntu өз жаңартуын орнатып жатса, аяқталғанын күтеді (10 минутқа дейін)..."
  for i in $(seq 1 60); do apt-get update -qq 2>/dev/null && break; sleep 10; done
  apt-get -o DPkg::Lock::Timeout=600 install -y -qq $PK >/dev/null
fi
id cs2bot >/dev/null 2>&1 || useradd --system --home-dir /var/lib/cs2bot --shell /usr/sbin/nologin cs2bot
install -d -o cs2bot -g cs2bot -m 750 /var/lib/cs2bot
if [ -d /opt/cs2bot/.git ]; then git -C /opt/cs2bot pull -q --ff-only; else git clone -q --depth 1 "$REPO" /opt/cs2bot; fi

echo "== 3/4 Токендер (қойғанда экранда көрінбейді, бұл қалыпты) =="
if [ -s /etc/cs2bot.env ]; then
  echo "Токендер бұрын енгізілген. Ауыстыру үшін: cs2bot tokens"
  ASK=0
else ASK=1; fi

cat > /usr/local/bin/cs2bot <<'CLI'
#!/usr/bin/env bash
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "root керек"; exit 1; }
T="cs2bot-results.timer cs2bot-today.timer cs2bot-top20.timer"
S=/var/lib/cs2bot
run() { ( set -a; . /etc/cs2bot.env; if [ -f /etc/cs2bot-news.env ]; then . /etc/cs2bot-news.env; fi; set +a; cd /opt/cs2bot; runuser -u cs2bot -- python3 -B "$@" ); }
case "${1:-}" in
  tokens)
    while :; do read -rsp "PandaScore токені: " P; echo; P=${P//[[:space:]]/}
      c=$(curl -4 -s -o /dev/null -m 20 -w '%{http_code}' -H "Authorization: Bearer $P" "https://api.pandascore.co/csgo/matches/past?per_page=1" || true)
      [ "$c" = 200 ] && { echo "✅ PandaScore токені дұрыс"; break; }; echo "❌ Қабылданбады (HTTP $c), қайта енгізіңіз"; done
    while :; do read -rsp "Telegram бот токені: " B; echo; B=${B//[[:space:]]/}
      if curl -4 -s -m 20 "https://api.telegram.org/bot$B/getMe" | grep -q '"ok":true'; then echo "✅ Telegram токені дұрыс"; break; fi
      echo "❌ Қабылданбады, қайта енгізіңіз"; done
    ( umask 077; printf '%s\n' "PANDASCORE_TOKEN=$P" "TELEGRAM_BOT_TOKEN=$B" "TELEGRAM_CHANNEL_ID=@alash_news" \
      "MAP_UPDATES=1" "TOP20_MODE=preview" "CS2BOT_STATE_DIR=$S" > /etc/cs2bot.env )
    r=$(curl -4 -s -m 20 "https://api.telegram.org/bot$B/getChatMember?chat_id=@alash_news&user_id=${B%%:*}" || true)
    grep -q '"can_post_messages":true' <<<"$r" && echo "✅ Бот @alash_news арнасында жариялай алады" || echo "❌ Бот арнада админ емес немесе жариялау құқығы жоқ" ;;
  test)
    echo "-- Нәтижелер --"; run cs2_results_bot.py --dry-run || true
    echo "-- Бүгінгі матчтар --"; run cs2_results_bot.py --today --dry-run || true
    echo "-- HLTV Top 20 --"; run hltv_top20.py --dry-run || true ;;
  start)
    git -C /opt/cs2bot pull -q --ff-only
    if grep -qE '^  schedule:' /opt/cs2bot/.github/workflows/*.yml; then
      echo "❌ GitHub-тағы кесте әлі қосулы: посттар екі рет шығады. Алдымен оны өшіру керек."; exit 1; fi
    for f in posted.json today_posted.txt top20_state.json; do
      if [ -f /opt/cs2bot/$f ] && [ ! -f $S/$f ]; then install -o cs2bot -g cs2bot -m 640 /opt/cs2bot/$f $S/$f; fi; done
    systemctl enable -q --now $T; echo "✅ Бот іске қосылды"; systemctl list-timers 'cs2bot-*' --no-pager ;;
  stop) systemctl disable -q --now $T; echo "⏹ Бот тоқтатылды" ;;
  status) systemctl list-timers 'cs2bot-*' --no-pager; journalctl -u 'cs2bot-*' -n 25 --no-pager -o cat ;;
  update) git -C /opt/cs2bot pull -q --ff-only; exec bash /opt/cs2bot/deploy/install.sh ;;
  preview) run preview_cards.py ;;
  news)
    while :; do read -rsp "Claude API кілті (экранда көрінбейді): " K; echo; K=${K//[[:space:]]/}
      r=$(printf 'x-api-key: %s\n' "$K" | curl -4 -s -m 60 -w '\n%{http_code}' -H @- -H "anthropic-version: 2023-06-01" -H "content-type: application/json" \
        -d '{"model":"claude-haiku-5-5","max_tokens":1000,"messages":[{"role":"user","content":"Reply: OK"}]}' https://api.anthropic.com/v1/messages || true)
      [ "${r##*$'\n'}" = 200 ] && { echo "✅ Claude API жұмыс істейді"; break; }
      echo "❌ Қабылданбады: ${r:0:300}"; echo "Қайта енгізіңіз не Ctrl+C басып шығыңыз."; done
    systemctl stop cs2bot-news.service 2>/dev/null || true
    C=$(shuf -i 100000-999999 -n 1)
    echo; echo "Telegram-да @Alash_CS2_Bot ботына мына кодты жазыңыз (5 минут ішінде):  $C"
    O=$(run news_bot.py --pair "$C"); [[ $O =~ ^[0-9]+$ ]] || { echo "❌ Байланыспады"; exit 1; }
    ( umask 077; printf '%s\n' "ANTHROPIC_API_KEY=$K" "OWNER_ID=$O" > /etc/cs2bot-news.env )
    systemctl enable -q cs2bot-news.service; systemctl restart cs2bot-news.service
    echo "✅ Жаңалық боты іске қосылды. Черновиктер жеке чатыңызға келеді." ;;
  threads)
    read -rsp "Threads токені (экранда көрінбейді): " T; echo; T=${T//[[:space:]]/}
    read -rsp "Threads App secret (білмесеңіз Enter): " AS; echo; AS=${AS//[[:space:]]/}
    export TH_TOKEN="$T" TH_SECRET="$AS"; run threads.py --setup ;;
  threads-off) rm -f $S/threads.json; echo "⏹ Threads ажыратылды" ;;
  news-off) systemctl disable -q --now cs2bot-news.service; echo "⏹ Жаңалық боты тоқтатылды" ;;
  *) echo "cs2bot test | preview | start | stop | status | update | tokens | news | news-off | threads | threads-off" ;;
esac
CLI
chmod 755 /usr/local/bin/cs2bot

unit() { # аты, команда, кесте...
  local n=$1 cmd=$2; shift 2
  cat > /etc/systemd/system/cs2bot-$n.service <<U
[Unit]
Description=Alash CS2 bot: $n
Wants=network-online.target
After=network-online.target
[Service]
Type=oneshot
User=cs2bot
WorkingDirectory=/opt/cs2bot
EnvironmentFile=/etc/cs2bot.env
EnvironmentFile=-/etc/cs2bot-news.env
ExecStart=/usr/bin/python3 -B $cmd
TimeoutStartSec=300
ProtectSystem=strict
ReadWritePaths=/var/lib/cs2bot
ProtectHome=yes
PrivateTmp=yes
NoNewPrivileges=yes
U
  { printf '[Unit]\nDescription=Alash CS2 bot timer: %s\n[Timer]\n' "$n"
    for c in "$@"; do echo "OnCalendar=$c"; done
    printf 'AccuracySec=10s\nPersistent=true\n[Install]\nWantedBy=timers.target\n'; } > /etc/systemd/system/cs2bot-$n.timer
}
unit results cs2_results_bot.py "*:0/3"
unit today "cs2_results_bot.py --today" "*-*-* 10:00:00 Asia/Qyzylorda"
unit top20 hltv_top20.py "*-*-* 21..22:02/10:00 Asia/Qyzylorda" "*-*-* *:07:00"
cat > /etc/systemd/system/cs2bot-news.service <<U
[Unit]
Description=Alash CS2 bot: HLTV news drafts
Wants=network-online.target
After=network-online.target
[Service]
User=cs2bot
WorkingDirectory=/opt/cs2bot
EnvironmentFile=/etc/cs2bot.env
EnvironmentFile=/etc/cs2bot-news.env
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 -B news_bot.py
Restart=always
RestartSec=20
ProtectSystem=strict
ReadWritePaths=/var/lib/cs2bot
ProtectHome=yes
PrivateTmp=yes
NoNewPrivileges=yes
[Install]
WantedBy=multi-user.target
U
systemctl daemon-reload
if systemctl is-active -q cs2bot-news.service; then systemctl restart cs2bot-news.service; fi
if [ $ASK = 1 ]; then cs2bot tokens; fi

echo "== 4/4 Сынақ (арнаға ештеңе жарияланбайды) =="
cs2bot test
echo
if systemctl is-active -q cs2bot-results.timer; then echo "✅ Жаңартылды, бот жұмыс істеп тұр."
else echo "Орнату аяқталды. Бот әлі посттамайды. Осы экранның скриншотын Claude-қа жіберіңіз."; fi
