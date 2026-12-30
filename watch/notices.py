"""What the exchanges announce: a coin is listed, taken off, tagged, gets a future or loses it. Three public sources: Binance's own Telegram
channel (its public web page), and the announcement endpoints in Bybit's and OKX's API documentation. No keys."""
import datetime as dt, html, re
from venues import BYBIT, OKX, get

TELEGRAM = "https://t.me/s/binance_announcements"
NOT_COINS = set("USDT USDC USD FDUSD BUSD TUSD USD1 USDE TRY EUR BRL GBP JPY AUD ZAR UAH IDR PLN RON ARS MXN COP CZK AND ON THE OF FOR TO IN WITH NEW SPOT UTC NFT API OTC VIP P2P VOTE FAQ APR APY AMA DEX CEX AI WEB3 BSC BEP20 ERC20 M USDS PRE TGE HODLER LAUNCHPOOL LAUNCHPAD MEGADROP ALPHA EARN MARGIN FUTURES PERPETUAL CONTRACT CONTRACTS LISTING DELISTING BINANCE BYBIT OKX WILL DELIST LIST ADD NOTICE UPDATE SWAP".split())
KINDS = (("tag", r"monitoring tag|special treatment|\bST\b.{0,20}(warning|label)"),
         ("future ends", r"(futures|perpetual|contract|swap).{0,80}delist|delist.{0,80}(futures|perpetual|contract|swap)"),
         ("delisting", r"\bdelist"),
         ("future listed", r"(futures|perpetual|contract|swap).{0,60}(launch|list)|(launch|list).{0,80}(futures|perpetual|contract|swap)"),
         ("listing", r"will list\b|\bnew listing|\blisting of\b|\bto list\b|\blists?\b.{0,40}\b(spot|trading)\b|now live on .{0,10}spot"))
SKIP = r"trading pair|margin|loan|convert|deposit|withdraw|copy trading|trading bot|leverage tier|tick size|earn\b"


def kind_of(title):
    """None when it isn't about a coin coming or going: pairs, margin and maintenance notices move nothing."""
    for k, rx in KINDS:
        if re.search(rx, title, re.I): return None if k != "tag" and re.search(SKIP, title, re.I) else k
    return None


def coins_in(title, known):
    """The tickers in a title, only those that trade somewhere we watch: '1000PEPEUSDT', '(ABC)', 'GLMR, GNS, HEI'."""
    out = []
    for w in re.findall(r"[A-Z0-9]{2,20}", re.sub(r"[-/_]", " ", title)):
        w = re.sub(r"(USDT|USDC|USD)$", "", w); w = re.sub(r"^(1000000|100000|10000|1000|1M)(?=[A-Z])", "", w)
        if w in known and w not in NOT_COINS and w not in out: out.append(w)
    return out


def telegram(page):
    """[(id, published ms, title)] from the public page of a Telegram channel, the first line of each post."""
    out = []
    for part in re.split(r'(?=data-post=")', page)[1:]:
        i, t, x = re.match(r'data-post="([^"]+)"', part), re.search(r'<time[^>]*datetime="([^"]+)"', part), re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', part, re.S)
        if not (i and t and x): continue
        text = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", x.group(1)))).strip(); first = next((q.strip() for q in text.split("\n") if q.strip()), "")
        out.append(("binance", i.group(1), int(dt.datetime.fromisoformat(t.group(1)).timestamp() * 1000), first[:300]))
    return out


def binance(): return telegram(get(TELEGRAM, text=True))


def bybit():
    return [("bybit", r.get("url") or r["title"], int(r.get("publishTime") or r.get("dateTimestamp") or 0), r["title"][:300]) for r in get(BYBIT + "announcements/index?locale=en-US&limit=20")["result"]["list"]]


def okx():
    return [("okx", r.get("url") or r["title"], int(r.get("pTime") or 0), r["title"][:300]) for d in get(OKX + "support/announcements?page=1")["data"] for r in d.get("details", [])]


SOURCES = {"binance": binance, "bybit": bybit, "okx": okx}
