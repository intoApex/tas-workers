#!/bin/bash
# Run on the NEW server as root:  curl -sL raw.githubusercontent.com/intoApex/tas-workers/move-fix/r | bash
# Starts the move in the background, so a dropped SSH session can't stop it, and for an hour lets the old server fetch
# the PUBLIC half of this server's one-time key from port 8999 (nothing else is served). Returns at once.
OLD=95.179.168.59
KEY=/root/.ssh/tas_move
mkdir -p /root/.ssh && chmod 700 /root/.ssh
[ -f "$KEY" ] || ssh-keygen -q -t ed25519 -N "" -C "tas-move-$(hostname)" -f "$KEY"
rm -rf /root/pubk && mkdir -p /root/pubk && cp "$KEY.pub" /root/pubk/k
pkill -f "http.server 8999" 2>/dev/null; pkill -f "bash /root/move.sh" 2>/dev/null
setsid timeout 3600 python3 -m http.server 8999 --directory /root/pubk >/dev/null 2>&1 < /dev/null &
curl -fsSL https://raw.githubusercontent.com/intoApex/tas-workers/move-fix/server/move.sh -o /root/move.sh || { echo "could not download move.sh"; exit 1; }
setsid nohup bash /root/move.sh "$OLD" > /root/move.log 2>&1 < /dev/null &
sleep 2
echo "move started in the background. Check it any time with:  tail -5 /root/move.log"
