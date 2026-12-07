#!/bin/bash
# Moves the TAS workers server to a new machine (written 2026-12-03 for the move from Vultr to Contabo).
#
# Run it on the NEW server, as root, from any folder:
#   curl -fsSL https://raw.githubusercontent.com/intoApex/tas-workers/main/server/move.sh -o move.sh && bash move.sh OLD_SERVER_IP
#
# What it does, in order:
#   1. Installs what the old server runs (Docker with compose, Caddy, git, jq, rsync, python3, cron) and sets the clock to UTC.
#   2. Makes a one-time SSH key and prints ONE line to paste on the old server, so this machine may copy from it.
#      It waits until that works. Only the public half of the key is ever shown.
#   3. Copies everything once while the old server keeps running: /srv/tas (data and public files), /etc/tas (the GitHub
#      dispatch token, owner and mode kept, never printed), /etc/caddy, /usr/local/bin/tas-*, the tas user's home and the
#      repo checkout, the crontabs and any tas* systemd units. The tas user gets the same numeric id as on the old server.
#   4. Stops the old server's jobs (crontab lines, tas* timers, containers). Nothing there is deleted: /root/tas-moved/undo.sh
#      on the old server puts it back exactly as it was.
#   5. Copies what changed since step 3, then starts the jobs here and runs the deploy once.
#   6. Removes the one-time key from both machines and says what is left: pointing workers.tradingagentstack.com here.
#
# Safe to run again (each step checks what is already done). A Strategy Lab run that was in progress on the old server is
# simply run again here: the lab only marks a day done when its run has finished.
set -euo pipefail

OLD="${1:?usage: bash move.sh OLD_SERVER_IP}"
KEY=/root/.ssh/tas_move
TAG="tas-move-$(hostname)"
SSH=(ssh -i "$KEY" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 -o BatchMode=yes "root@$OLD")
RSYNC=(rsync -aHX --numeric-ids -e "ssh -i $KEY -o StrictHostKeyChecking=accept-new -o BatchMode=yes")
say() { printf '\n== %s\n' "$*"; }
rs() {  # rsync from the old server; exit 24 (a file vanished while the old server was still writing) is fine
  local rc=0; "${RSYNC[@]}" "$@" || rc=$?
  [ "$rc" = 0 ] || [ "$rc" = 24 ] || return "$rc"
}

[ "$(id -u)" = 0 ] || { echo "run this as root"; exit 1; }

say "1/6 Installing Docker, Caddy, git, jq, rsync, python3 and cron"
. /etc/os-release
case "$ID $VERSION_ID" in
  "ubuntu 24.04"|"ubuntu 24.10"|"ubuntu 25.04"|"ubuntu 25.10"|"ubuntu 26.04"|"debian 12"|"debian 13") ;;
  *) echo "this server runs $PRETTY_NAME; reinstall it with Ubuntu 24.04 (older systems have no caddy package); stopping"; exit 1 ;;
esac
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
if [ "$ID" = ubuntu ] && ! apt-cache show caddy >/dev/null 2>&1; then  # caddy and docker-compose-v2 are in universe
  apt-get install -y -qq software-properties-common >/dev/null && add-apt-repository -y universe >/dev/null && apt-get update -qq
fi
apt-get install -y -qq ca-certificates curl git jq rsync python3 cron ufw docker.io docker-compose-v2 caddy >/dev/null
systemctl enable --now docker cron >/dev/null 2>&1 || true
timedatectl set-timezone UTC 2>/dev/null || true
docker compose version >/dev/null || { echo "docker compose is missing after the install; stopping"; exit 1; }

say "2/6 One-time key so this server may copy from $OLD"
mkdir -p /root/.ssh && chmod 700 /root/.ssh
[ -f "$KEY" ] || ssh-keygen -q -t ed25519 -N "" -C "$TAG" -f "$KEY"
if ! "${SSH[@]}" true 2>/dev/null; then
  echo
  echo "Open a second window, log in to the OLD server (ssh root@$OLD) and paste this one line:"
  echo
  echo "  printf '\\n%s\\n' '$(cat "$KEY.pub")' >> /root/.ssh/authorized_keys"
  # printf starts a new line: if that file's last line has no line break (GitHub's /<user>.keys has none), a plain echo
  # would glue the key onto it and break both (2026-12-07)
  echo
  echo "Waiting for it (up to 30 minutes)..."
  for _ in $(seq 1 360); do "${SSH[@]}" true 2>/dev/null && break; sleep 5; done
  "${SSH[@]}" true || { echo "still can't log in to $OLD with the one-time key; stopping"; exit 1; }
fi
echo "connected to $OLD"

say "3/6 First copy, while the old server keeps running"
read -r OLD_UID OLD_GID <<<"$("${SSH[@]}" 'echo "$(id -u tas) $(id -g tas)"')"
used=$("${SSH[@]}" "du -sx --block-size=1G /srv/tas 2>/dev/null | cut -f1")
free=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
echo "old /srv/tas: ${used} GB, free here: ${free} GB"
[ "$used" -lt "$free" ] || { echo "not enough disk here; stopping"; exit 1; }
if ! id tas >/dev/null 2>&1; then
  if getent passwd "$OLD_UID" >/dev/null; then echo "user id $OLD_UID is already taken here by $(getent passwd "$OLD_UID" | cut -d: -f1); stopping"; exit 1; fi
  getent group "$OLD_GID" >/dev/null || groupadd -g "$OLD_GID" tas
  useradd -m -u "$OLD_UID" -g "$OLD_GID" -s /bin/bash tas
fi
usermod -aG docker tas
# the repo checkout tas-deploy uses: the first path it names that is a git checkout there (2026-12-08: the first match used
# to be "//github.com/intoApex/tas-workers", from the clone URL in that script, which stopped the copy)
REPO=$("${SSH[@]}" 'for d in $(grep -ohE "/[A-Za-z0-9_./-]*tas-workers" /usr/local/bin/tas-deploy 2>/dev/null) /opt/tas-workers /home/tas/tas-workers /root/tas-workers /srv/tas-workers; do [ -d "$d/.git" ] && { echo "$d"; break; }; done' || true)
echo "repo checkout on the old server: ${REPO:-none found (the deploy will fetch it)}"
copy() {  # copy() [--delete]: the whole set, from the old server
  local extra=("$@")
  rs "${extra[@]}" "root@$OLD:/srv/tas/" /srv/tas/
  rs "${extra[@]}" "root@$OLD:/home/tas/" /home/tas/
  if "${SSH[@]}" "test -d /etc/tas"; then mkdir -p /etc/tas; rs "${extra[@]}" "root@$OLD:/etc/tas/" /etc/tas/; fi
  if "${SSH[@]}" "test -d /etc/caddy"; then mkdir -p /etc/caddy; rs "root@$OLD:/etc/caddy/" /etc/caddy/; fi
  # Caddy's certificates, so the site's certificate works here from the first request after the address changes
  if "${SSH[@]}" "test -d /var/lib/caddy"; then mkdir -p /var/lib/caddy; rs "root@$OLD:/var/lib/caddy/" /var/lib/caddy/; chown -R caddy:caddy /var/lib/caddy; fi
  rs "root@$OLD:/usr/local/bin/tas-*" /usr/local/bin/ 2>/dev/null || true
  if [ -n "$REPO" ] && [[ "$REPO" != /home/tas/* ]] && [[ "$REPO" != /srv/tas/* ]]; then
    mkdir -p "$REPO"; rs "${extra[@]}" "root@$OLD:$REPO/" "$REPO/"
  fi
}
mkdir -p /srv/tas
copy
echo "first copy done"

say "4/6 Stopping the jobs on the old server (nothing there is deleted)"
"${SSH[@]}" 'bash -s' <<'OLDSIDE'
set -u
B=/root/tas-moved; mkdir -p "$B"
if [ ! -f "$B/STOPPED" ]; then
  crontab -l -u tas >"$B/cron-tas" 2>/dev/null && crontab -r -u tas || true
  if crontab -l >"$B/cron-root" 2>/dev/null; then grep -v 'tas' "$B/cron-root" | crontab - ; fi
  : >"$B/units"
  for u in $(systemctl list-unit-files 'tas*' --no-legend 2>/dev/null | awk '$2=="enabled"{print $1}'); do
    systemctl disable --now "$u" >/dev/null 2>&1 && echo "$u" >>"$B/units"
  done
  docker ps -q >"$B/containers"
  if [ -s "$B/containers" ]; then
    xargs -r docker update --restart=no <"$B/containers" >/dev/null
    xargs -r docker stop <"$B/containers" >/dev/null
  fi
  cat >"$B/undo.sh" <<'UNDO'
#!/bin/bash
# Puts the old TAS workers server back the way it was before the move.
B=/root/tas-moved
[ -s "$B/cron-tas" ] && crontab -u tas "$B/cron-tas"
[ -s "$B/cron-root" ] && crontab "$B/cron-root"
while read -r u; do [ -n "$u" ] && systemctl enable --now "$u"; done <"$B/units"
xargs -r docker update --restart=unless-stopped <"$B/containers" >/dev/null 2>&1
xargs -r docker start <"$B/containers" >/dev/null 2>&1
rm -f "$B/STOPPED"; echo "old server restarted"
UNDO
  chmod 700 "$B/undo.sh"
  touch "$B/STOPPED"
fi
for _ in $(seq 1 180); do  # let a deploy or a host job that was already running finish (up to 30 minutes)
  pgrep -f 'deploy.sh|tas-deploy|okx/metrics.py|vaults/scan.py|traders.py|funding/carry.py|dhedge/snapshot.py' >/dev/null || break
  sleep 10
done
echo "old server stopped; to undo: bash /root/tas-moved/undo.sh"
OLDSIDE

say "5/6 Copying what changed, then starting here"
copy --delete
crontab -l -u tas >/dev/null 2>&1 || { "${SSH[@]}" 'cat /root/tas-moved/cron-tas 2>/dev/null' | crontab -u tas - || true; }
if ! crontab -l 2>/dev/null | grep -q tas; then
  { crontab -l 2>/dev/null || true; "${SSH[@]}" "grep 'tas' /root/tas-moved/cron-root 2>/dev/null" || true; } | crontab -
fi
# every tas* unit file and drop-in folder (a timer's .service is "static", so it is copied even though only the timer was enabled)
if "${SSH[@]}" 'ls -d /etc/systemd/system/tas* >/dev/null 2>&1'; then
  rs "root@$OLD:/etc/systemd/system/tas*" /etc/systemd/system/ && systemctl daemon-reload || true
fi
for u in $("${SSH[@]}" 'cat /root/tas-moved/units 2>/dev/null' || true); do
  systemctl enable --now "$u" >/dev/null || echo "could not start $u here: check it with systemctl status $u"
done
"${SSH[@]}" 'cat /root/.ssh/authorized_keys' | grep -v "tas-move-" >>/root/.ssh/authorized_keys || true
sort -u /root/.ssh/authorized_keys -o /root/.ssh/authorized_keys; chmod 600 /root/.ssh/authorized_keys
ufw allow 22/tcp >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw --force enable >/dev/null
systemctl restart caddy || true
if [ -x /usr/local/bin/tas-deploy ]; then
  echo "running the deploy once (pulls the repo and starts the containers; the first image pull takes a few minutes)"
  if crontab -l -u tas 2>/dev/null | grep -q tas-deploy; then RUN=(runuser -u tas --); else RUN=(); fi  # as whoever ran it on the old server
  timeout 1800 "${RUN[@]}" /usr/local/bin/tas-deploy || echo "the deploy reported a problem: it runs again on its own every 10 minutes"
fi
docker ps --format '{{.Names}}' | sed 's/^/  running: /' || true

say "6/6 Cleaning up the one-time key"
"${SSH[@]}" "sed -i '/tas-move-/d' /root/.ssh/authorized_keys" || true
rm -f "$KEY" "$KEY.pub"
IP=$(curl -fsS4 --max-time 10 https://api.ipify.org || hostname -I | awk '{print $1}')
cat <<DONE

Done. This server now runs the workers. Left to do:
  - Point workers.tradingagentstack.com at $IP (an A record). Caddy gets its certificate on its own once it does.
  - Keep the old server for two days. If anything is wrong, run on the old server: bash /root/tas-moved/undo.sh
DONE
