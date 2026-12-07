#!/bin/bash
# Run on the OLD server (95.179.168.59) as root:  curl -sL raw.githubusercontent.com/intoApex/tas-workers/move-fix/l | bash
# Gives Ahsen's own SSH login back (his GitHub key) and lets the new server's one-time key in, fetched from the new server.
NEW=77.216.213.135
AK=/root/.ssh/authorized_keys
mkdir -p /root/.ssh && chmod 700 /root/.ssh && touch "$AK" && chmod 600 "$AK"
sed -i '/tas-move-/d' "$AK"   # the line where the earlier paste got glued onto his key: broken either way
printf '\n' >> "$AK"
if curl -fsS https://github.com/intoApex.keys >> "$AK"; then printf '\n' >> "$AK"; echo "your own SSH key: added back"; fi
for _ in $(seq 1 60); do
  k=$(curl -fsS --max-time 10 "http://$NEW:8999/k" 2>/dev/null)
  if printf '%s' "$k" | grep -qE '^ssh-ed25519 [A-Za-z0-9+/=]+ tas-move-[A-Za-z0-9.-]+$'; then
    printf '%s\n' "$k" >> "$AK"; echo "the new server's one-time key: added. The move carries on by itself now."; exit 0
  fi
  sleep 10
done
echo "could not get the key from the new server ($NEW port 8999) in 10 minutes: tell Claude"
