#!/bin/bash
# Runs on the TAS workers server every 10 minutes, as the `tas` user, after the server pulls this repo
# (see the server's /usr/local/bin/tas-deploy). Must be safe to run again and again.
#
# Rules for everything in this repo:
#   - No API keys, tokens, passwords or wallet keys. Bots run in dry-run (paper) mode on public market data.
#     One exception, the owner's decision on 2026-11-23: a GitHub token that can only start the site's workflows, kept in
#     /etc/tas/github-dispatch-token on the host (never in this repo, never in a folder a container mounts) and read only by
#     dispatch/data_tracks.py below.
#     A second, 2026-12-18: the lab's intake key, a private key this server makes for itself (see "The lab's intake key" below).
#   - Public data only, through public or official endpoints, at a polite rate.
#   - Output goes to /srv/tas/public (served read-only at https://workers.tradingagentstack.com/)
#     or /srv/tas/data (kept on the server, not served).
set -uo pipefail
cd "$(dirname "$0")"

PUBLIC=/srv/tas/public
DATA=/srv/tas/data
mkdir -p "$PUBLIC" "$DATA"

# The lab's intake key (2026-12-18, owner: strategies people describe, and sealed runs). The second key the server holds after
# the dispatch token: a private key it makes for itself, once, here, and never prints, copies or commits. Only the lab-intake
# service mounts it (no network, no third-party code). Its public half is published at $PUBLIC/lab-intake/key.pub.pem (and
# kept in strategy-lab/intake/key.pub.pem) so the build session can seal strategy files that only this server can open.
# server/move.sh carries it to a new server with the rest of /srv/tas/data, so files sealed before a move still open.
KEYDIR="$DATA/lab-intake"
if [ ! -s "$KEYDIR/key.pem" ] && command -v openssl >/dev/null 2>&1; then
  mkdir -p "$KEYDIR" && chmod 700 "$KEYDIR"
  (umask 077; openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out "$KEYDIR/key.pem.tmp" >/dev/null 2>&1) \
    && mv "$KEYDIR/key.pem.tmp" "$KEYDIR/key.pem"
fi
if [ -s "$KEYDIR/key.pem" ] && { [ ! -s "$PUBLIC/lab-intake/key.pub.pem" ] || [ "$KEYDIR/key.pem" -nt "$PUBLIC/lab-intake/key.pub.pem" ]; }; then
  mkdir -p "$PUBLIC/lab-intake"
  openssl pkey -in "$KEYDIR/key.pem" -pubout -out "$PUBLIC/lab-intake/key.pub.pem.tmp" >/dev/null 2>&1 \
    && mv "$PUBLIC/lab-intake/key.pub.pem.tmp" "$PUBLIC/lab-intake/key.pub.pem"
fi

# Services: anything defined in compose.yaml runs under Docker with restart policies.
if [ -f compose.yaml ] && docker compose config --services 2>/dev/null | grep -q .; then
  docker compose up -d --build --remove-orphans --quiet-pull >/dev/null 2>&1 \
    && compose_state="up" || compose_state="failed"
else
  compose_state="no services yet"
fi

# Probes: one-off checks of public endpoints, run at most once an hour each (results in $PUBLIC/probe-*.json).
for probe in probes/*.sh; do
  [ -x "$probe" ] || continue
  stamp="$DATA/.$(basename "$probe").last"
  if [ ! -f "$stamp" ] || [ -n "$(find "$stamp" -mmin +59 2>/dev/null)" ]; then
    timeout 120 "$probe" >/dev/null 2>&1; touch "$stamp"
  fi
done

# Derived public files (hourly): OKX lead-trader records from the latest snapshot.
stamp="$DATA/.okx_metrics.last"
if [ ! -f "$stamp" ] || [ -n "$(find "$stamp" -mmin +59 2>/dev/null)" ] || [ okx/metrics.py -nt "$stamp" ] || [ -n "$(find "$DATA/okx" -name detail.json.gz -newer "$stamp" 2>/dev/null | head -1)" ]; then
  timeout 300 python3 okx/metrics.py >/dev/null 2>"$DATA/okx_metrics.err"; touch "$stamp"
fi

# dHEDGE vaults (daily, after 00:30 UTC): raw snapshot kept on the server, public summary in $PUBLIC/dhedge/vaults.json.
day="$(date -u +%F)"
if [ "$(date -u +%H%M)" -ge 0030 ] && { [ "$(cat "$DATA/.dhedge.day" 2>/dev/null)" != "$day" ] || [ dhedge/snapshot.py -nt "$DATA/.dhedge.day" ]; }; then
  timeout 300 python3 dhedge/snapshot.py >"$DATA/dhedge.log" 2>&1 && echo "$day" > "$DATA/.dhedge.day"
fi

# Vaults on more venues (daily, after 00:45 UTC): Paradex, Orderly and Kamino from their own public APIs.
# Raw lists stay on the server; public summaries in $PUBLIC/vaults/<venue>.json, health in $PUBLIC/vaults/status.json.
if [ "$(date -u +%H%M)" -ge 0045 ] && { [ "$(cat "$DATA/.vaults.day" 2>/dev/null)" != "$day" ] || [ vaults/scan.py -nt "$DATA/.vaults.day" ]; }; then
  timeout 900 python3 vaults/scan.py >"$DATA/vaults.log" 2>&1; echo "$day" > "$DATA/.vaults.day"
fi

# Hyperliquid top traders (daily, after 01:15 UTC): the leaderboard's biggest 30-day winners, each wallet's record worked out
# from Hyperliquid's own account history, and the wallets we have watched since they first made the list.
# Public summary in $PUBLIC/hl/traders.json, health in $PUBLIC/hl/status.json. The day is stamped whether or not the run
# worked, so a bad day is tried again tomorrow (or as soon as the script changes), not every ten minutes.
if [ "$(date -u +%H%M)" -ge 0115 ] && { [ "$(cat "$DATA/.hltraders.day" 2>/dev/null)" != "$day" ] || [ hyperliquid/traders.py -nt "$DATA/.hltraders.day" ]; }; then
  timeout 900 python3 hyperliquid/traders.py >"$DATA/hltraders.log" 2>&1; echo "$day" > "$DATA/.hltraders.day"
fi

# Polymarket top traders (daily, after 01:30 UTC): the leaderboard's biggest 30-day winners, each wallet's lifetime profit day
# by day from Polymarket's own Data API, and the wallets we have watched since they first made the list.
# Public summary in $PUBLIC/polymarket/traders.json, health in $PUBLIC/polymarket/status.json. Stamped whether or not it worked.
if [ "$(date -u +%H%M)" -ge 0130 ] && { [ "$(cat "$DATA/.pmtraders.day" 2>/dev/null)" != "$day" ] || [ polymarket/traders.py -nt "$DATA/.pmtraders.day" ]; }; then
  timeout 900 python3 polymarket/traders.py >"$DATA/pmtraders.log" 2>&1; echo "$day" > "$DATA/.pmtraders.day"
fi

# Bybit's recommended copy traders (daily, after 01:45 UTC): the short list Bybit recommends for Classic copy trading, with
# Bybit's own 30-day figures, our worst drop from its ROI curve when that curve can be read, and each trader's record since
# we first saw them. No key. Bybit refuses US servers, so this can only run here. Public summary in $PUBLIC/bybit/traders.json,
# health and number formats in $PUBLIC/bybit/status.json. Stamped whether or not it worked; reruns when the script changes.
if [ "$(date -u +%H%M)" -ge 0145 ] && { [ "$(cat "$DATA/.bybittraders.day" 2>/dev/null)" != "$day" ] || [ bybit/traders.py -nt "$DATA/.bybittraders.day" ]; }; then
  timeout 300 python3 bybit/traders.py >"$DATA/bybittraders.log" 2>&1; echo "$day" > "$DATA/.bybittraders.day"
fi

# Funding rates and the delta-neutral carry (daily, after 02:00 UTC): each venue's public funding history for the biggest
# coins (Hyperliquid, Binance, Bybit, dYdX), kept on the server and topped up daily; the first run reads a year. Public summary
# in $PUBLIC/funding/carry.json, health in $PUBLIC/funding/status.json. Binance and Bybit refuse US servers, so it runs here.
# Stamped whether or not it worked; reruns when the script changes.
if [ "$(date -u +%H%M)" -ge 0200 ] && { [ "$(cat "$DATA/.funding.day" 2>/dev/null)" != "$day" ] || [ funding/carry.py -nt "$DATA/.funding.day" ]; }; then
  timeout 1800 python3 funding/carry.py >"$DATA/funding.log" 2>&1; echo "$day" > "$DATA/.funding.day"
fi

# Every Binance USDT perpetual, one file a day (2026-12-30): its candle, the spot candle and the funding paid, in $PUBLIC/market/days/,
# written once after the day has ended. It stops at once when nothing is missing and works for at most four minutes a start, so
# the first run, which reads back to June 2026, takes several of these ten-minute rounds. Binance's futures API refuses US servers.
if [ "$(date -u +%H%M)" -ge 0010 ]; then timeout 400 python3 market/futures_daily.py >>"$DATA/market.log" 2>&1; tail -c 200000 "$DATA/market.log" > "$DATA/market.log.new" && mv "$DATA/market.log.new" "$DATA/market.log"; fi
# The same for Binance's futures on stocks, funds, metals and energy (2026-12-31), in $PUBLIC/market/stocks/: two minutes a start at most.
if [ "$(date -u +%H%M)" -ge 0010 ]; then MARKET_KIND=TRADIFI_PERPETUAL MARKET_DATA="$DATA/market-stocks" MARKET_PUBLIC="$PUBLIC/market/stocks" MARKET_BUDGET=120 timeout 200 python3 market/futures_daily.py >"$DATA/market-stocks.log" 2>&1; fi

# Start the site's "Data tracks" workflow as soon as the day's lab results are in (2026-11-23). GitHub starts its 01:17 UTC
# schedule six to seven hours late, so the leverage board reached the site five hours after it finished.
# Once per leverage-board run, when it is from today and the spot lab has finished too (or it's past 07:00 UTC). Runs on the
# host, not in a container: the token never goes near the labs, which run community and AI-written code. No token file, no request.
# Log: $DATA/datatracks-dispatch.log; public record of the last request: $PUBLIC/data-tracks-dispatch.json.
timeout 60 python3 dispatch/data_tracks.py >>"$DATA/datatracks-dispatch.log" 2>&1

# What is deployed (read by the TAS site and the weekly scorecard).
jq -n \
  --arg at "$(date -u +%FT%TZ)" \
  --arg commit "$(git rev-parse --short HEAD)" \
  --arg compose "$compose_state" \
  --argjson running "$(docker ps --format '{{.Names}}' 2>/dev/null | jq -R . | jq -s . || echo '[]')" \
  '{at:$at, commit:$commit, compose:$compose, containers:$running}' > "$PUBLIC/deploy.json.tmp" \
  && mv "$PUBLIC/deploy.json.tmp" "$PUBLIC/deploy.json"
