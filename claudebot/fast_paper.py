#!/usr/bin/env python3
"""ClaudeBot full-speed paper trader (PAPER MONEY ONLY: the repo's Alpaca paper account).

Board 2026-12-19 ("do whatever makes the most"). The only Top-pick version that beat holding SPY on 2025-26 history
after realistic penny spreads (top_pick_research.py `tick_top1`: $100 -> ~$184 vs ~$125) needs 5-minute entries and
exits. ClaudeBot's Robinhood executor runs hourly, and traded that way the edge was gone (`hbtick_top1`). This tests
the full-speed version going forward, with real order handling and NO real money:

  * Every trading evening the research publishes tomorrow's top-10 strategy+stock list (`liveTopList`, ranked on
    the last 60 sessions with penny-spread costs, walk-forward).
  * `run` (GitHub Actions, market hours): every 5 minutes, checks those 10 pairs on today's IEX 5-minute bars with
    the backtest's own signal code (daytrade_backtest.simulate). The first pair to fire gets ONE paper bracket order:
    a market buy with the strategy's stop (and target, when it has one) held by Alpaca. One trade a session.
  * `close` (15:41 ET, or 20 minutes before an early close): sells anything still open (the strategies' time exit),
    reconciles the real paper fills and writes docs/data/claudebot-fast-paper.json.

It only ever calls paper-api.alpaca.markets and data.alpaca.markets (asserted in http()). It never touches Robinhood,
never changes a live desk, and its results can only reach real money through the board's gates (CEO.md).
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "docs", "data", "claudebot-fast-paper.json")
RESEARCH = os.path.join(ROOT, "docs", "data", "claudebot-top-pick-research.json")
sys.path.insert(0, HERE)
import top_pick as tp  # noqa: E402

_s = importlib.util.spec_from_file_location("dtb", os.path.join(HERE, "daytrade_backtest.py"))
dtb = importlib.util.module_from_spec(_s); _s.loader.exec_module(dtb)
ET = dtb.ET

PAPER = "https://paper-api.alpaca.markets"
DATA = "https://data.alpaca.markets"
PREFIX = "cbfast-"
NOTIONAL = 1000.0          # buys whole shares worth about this much (paper); results are kept as % and a $100 line
LAST_ENTRY_HM = (15, 10)   # the backtest never enters in the last 30 minutes before its 15:40 exit
EXIT_HM = (15, 40)
MIN_EDGE = 0.001           # skip a target within 0.1% of the price: nothing left to gain
START_HM = (9, 20)         # the trade run should be watching before the 9:30 open (gap rules fire on the first bar)
RELAY_MIN = 330            # a waiting run sleeps at most this long, then hands off (GitHub jobs stop at 6 hours)


# ------------------------------------------------------------------ plumbing
def http(method, url, body=None, tries=4):
    if not (url.startswith(PAPER + "/") or url.startswith(DATA + "/")):
        raise AssertionError("fast_paper only talks to Alpaca's PAPER trading API and market data: " + url)
    key, sec = os.environ["ALPACA_API_KEY"], os.environ["ALPACA_API_SECRET"]
    data = json.dumps(body).encode() if body is not None else None
    for i in range(tries):
        req = urllib.request.Request(url, data=data, method=method, headers={
            "APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec, "Content-Type": "application/json", "User-Agent": "teststock"})
        try:
            raw = urllib.request.urlopen(req, timeout=30).read()
            return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:300]
            if e.code in (429, 500, 502, 503, 504) and i < tries - 1 and method == "GET":
                time.sleep(3 * (i + 1)); continue
            raise RuntimeError(f"{method} {url.split('?')[0]} -> HTTP {e.code}: {msg}")
        except (urllib.error.URLError, TimeoutError):
            if i < tries - 1 and method == "GET":
                time.sleep(3 * (i + 1)); continue
            raise


def et_now():
    return datetime.now(timezone.utc).astimezone(ET)


def hm(t):
    return t.hour * 60 + t.minute


def iso(t):
    return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def output(**kw):
    """GitHub job outputs (the close job reads them)."""
    p = os.environ.get("GITHUB_OUTPUT")
    for k, v in kw.items():
        print(f"{k}={v}")
        if p:
            with open(p, "a") as f:
                f.write(f"{k}={v}\n")


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


# ------------------------------------------------------------------ signal logic (pure, tested)
def conv(b):
    return {"t": datetime.fromisoformat(b["t"].replace("Z", "+00:00")), "o": float(b["o"]), "h": float(b["h"]),
            "l": float(b["l"]), "c": float(b["c"]), "v": float(b.get("v") or 0)}


def fires_now(st, p, bars, pc):
    """bars: today's CLOSED regular-session 5-minute bars, in order. Returns the backtest's own trade dict if
    daytrade_backtest.simulate would enter at the open of the bar that starts now (right after the last closed bar),
    else None. The session is padded with flat placeholder bars so simulate's full-day checks run; a placeholder
    is only ever the entry bar, never the trigger, so a signal that already fired earlier (or fires later) is None."""
    if not bars or not pc:
        return None
    last = bars[-1]
    nt = last["t"] + timedelta(minutes=5)
    pad = [{"t": nt + timedelta(minutes=5 * i), "o": last["c"], "h": last["c"], "l": last["c"], "c": last["c"], "v": 1.0}
           for i in range(max(1, 22 - len(bars)))]
    t = dtb.simulate(st, p, list(bars) + pad, pc)
    if not t or t["entryT"] != iso(nt):
        return None
    return t


def levels(st, p, bars, pc, px):
    """The strategy's own stop and target, anchored to the expected fill px (same rules as simulate).
    Returns (stop, target_or_None) or None when there's nothing to trade."""
    if st == "orb":
        n = p["mins"] // 5
        stop = min(b["l"] for b in bars[:n])
        target = px + p["r"] * (px - stop) if p.get("r") else None
    elif st in ("gap", "gaplive"):
        stop, target = px * (1 - p["stop"] / 100), pc
    elif st == "vwap":
        pv = vol = 0.0
        for b in bars:
            w = max(b["v"], 1.0); pv += (b["h"] + b["l"] + b["c"]) / 3 * w; vol += w
        stop, target = px * (1 - p["k"] / 100), (pv / vol if vol else None)
    elif st == "mom":
        stop, target = px * (1 - 0.005), None
    else:
        return None
    if stop >= px or (target is not None and target <= px * (1 + MIN_EDGE)):
        return None
    return stop, target


def rp(x, up=False):
    """Alpaca price ticks: cents at $1+, 4 decimals below. Stops round down, targets up (never tighter than planned)."""
    q = 100 if x >= 1 else 10000
    return (math.ceil(x * q) if up else math.floor(x * q)) / q


def order_body(day, st, sym, px, stop, target):
    qty = max(1, int(NOTIONAL // px))
    b = {"symbol": sym, "qty": str(qty), "side": "buy", "type": "market", "time_in_force": "day",
         "order_class": "bracket" if target else "oto", "stop_loss": {"stop_price": f"{rp(stop):g}"},
         "client_order_id": f"{PREFIX}{day}-{st}-{sym}"[:48]}
    if target:
        b["take_profit"] = {"limit_price": f"{rp(target, up=True):g}"}
    return b


def wake_in(now):
    """Seconds until 20s past the next 5-minute boundary (when the bar that just closed is published)."""
    secs = (now.minute % 5) * 60 + now.second + now.microsecond / 1e6
    return 20 - secs if secs < 20 else 300 - secs + 20


def choose(top, signals):
    """top: liveTopList pairs, best first. signals: {pair: trade dict} firing now. Best-ranked one wins."""
    for i, r in enumerate(top):
        if r["pair"] in signals:
            return i + 1, r, signals[r["pair"]]
    return None


def reconcile(orders):
    """orders: Alpaca orders (nested=true) from the last days. Returns {entry client id: trade} for entries whose
    shares have all been sold again, plus the list still open. Real paper fills only."""
    entries = [o for o in orders if o.get("client_order_id", "").startswith(PREFIX) and o.get("side") == "buy"
               and o.get("status") == "filled" and float(o.get("filled_qty") or 0) > 0]
    done, still_open = {}, []
    for e in entries:
        cid, sym, q = e["client_order_id"], e["symbol"], float(e["filled_qty"])
        sells = [lg for lg in (e.get("legs") or []) if lg.get("side") == "sell"]
        sells += [o for o in orders if o.get("side") == "sell" and o.get("client_order_id") == exit_client_id(cid)]
        filled = [s for s in sells if float(s.get("filled_qty") or 0) > 0]
        fq = sum(float(s["filled_qty"]) for s in filled)
        if fq + 1e-9 < q:
            still_open.append(cid); continue
        ex = sum(float(s["filled_qty"]) * float(s["filled_avg_price"]) for s in filled) / fq
        en = float(e["filled_avg_price"])
        last = max(filled, key=lambda s: s.get("filled_at") or "")
        typ = last.get("type")
        reason = "target" if typ == "limit" else "stop" if typ in ("stop", "stop_limit") else "time"
        parts = cid[len(PREFIX):].split("-")          # YYYY-MM-DD-strategy-SYMBOL
        d, st = "-".join(parts[:3]), parts[3]
        done[cid] = {"day": d, "strategy": st, "name": dtb.NAMES.get(st, st), "symbol": sym, "qty": q,
                     "entryFill": round(en, 4), "exitFill": round(ex, 4), "retPct": round(100 * (ex / en - 1), 3),
                     "reason": reason, "entryAt": e.get("filled_at"), "exitAt": last.get("filled_at")}
    return done, still_open


def exit_client_id(entry_cid):
    """Client id for our own time-exit sell, derived from the entry so reconcile() can match it."""
    return entry_cid.replace(PREFIX, PREFIX + "x-", 1)[:48]


# ------------------------------------------------------------------ broker steps
def wait_plan(now):
    """CEO 2026-12-27: GitHub started every scheduled 9:20 ET run of this test 5-8 hours late (12-21..12-25), so the
    test never saw a morning. A chain of `wait` runs started by workflow_dispatch (which GitHub starts at once) now
    sleeps until START_HM ET on the next trading day and then dispatches the trade run. Pure: returns
    (next_mode, sleep_seconds). next_mode 'trade' = dispatch the trade run after sleeping; 'wait' = hand off to a
    fresh waiting run (a job can't sleep past 6 hours). Holidays and early closes come from mktcal."""
    import mktcal
    loc = now.astimezone(ET)
    d = loc.date()
    while True:
        if mktcal.is_trading_day(d):
            target = datetime.combine(d, datetime.min.time(), ET).replace(hour=START_HM[0], minute=START_HM[1])
            last_entry = min(LAST_ENTRY_HM[0] * 60 + LAST_ENTRY_HM[1], mktcal.close_minute(d) + 60 - 50)  # CT -> ET
            end = datetime.combine(d, datetime.min.time(), ET) + timedelta(minutes=last_entry)
            if now < end:
                break
        d += timedelta(days=1)
    secs = max(0.0, (target - now).total_seconds())
    if secs <= RELAY_MIN * 60:
        return "trade", secs
    return "wait", float(RELAY_MIN * 60)


def wait():
    nxt, secs = wait_plan(datetime.now(timezone.utc))
    print(f"sleeping {secs / 60:.0f} min, then dispatching a {nxt} run")
    time.sleep(secs)
    output(next=nxt)
    return 0


def session_today():
    d = et_now().date().isoformat()
    cal = http("GET", f"{PAPER}/v2/calendar?start={d}&end={d}") or []
    if not cal or cal[0].get("date") != d:
        return None
    o, c = cal[0]["open"], cal[0]["close"]
    return {"day": d, "open": tuple(map(int, o.split(":"))), "close": tuple(map(int, c.split(":")))}


def our_orders(days_back=10):
    after = iso(datetime.now(timezone.utc) - timedelta(days=days_back))
    out = http("GET", f"{PAPER}/v2/orders?status=all&nested=true&direction=asc&limit=500&after={urllib.parse.quote(after)}") or []
    return [o for o in out if o.get("client_order_id", "").startswith(PREFIX)]


def bars_today(syms, day):
    start = iso(datetime.combine(date.fromisoformat(day), datetime.min.time(), ET).replace(hour=9, minute=30))
    out, tok = {}, None
    while True:
        q = (f"{DATA}/v2/stocks/bars?symbols={','.join(sorted(syms))}&timeframe=5Min&start={urllib.parse.quote(start)}"
             f"&adjustment=split&feed=iex&limit=10000" + (f"&page_token={tok}" if tok else ""))
        d = http("GET", q)
        for s, bs in (d.get("bars") or {}).items():
            out.setdefault(s, []).extend(conv(b) for b in bs)
        tok = d.get("next_page_token")
        if not tok:
            break
    now = datetime.now(timezone.utc) - timedelta(seconds=5)
    return {s: [b for b in sorted(bs, key=lambda b: b["t"]) if b["t"] + timedelta(minutes=5) <= now
                and 9 * 60 + 30 <= hm(b["t"].astimezone(ET)) < 16 * 60] for s, bs in out.items()}


def prev_closes(syms, day):
    start = (date.fromisoformat(day) - timedelta(days=12)).isoformat()
    d = http("GET", f"{DATA}/v2/stocks/bars?symbols={','.join(sorted(syms))}&timeframe=1Day&start={start}&end={day}"
                    f"&adjustment=split&feed=iex&limit=1000")
    out = {}
    for s, bs in (d.get("bars") or {}).items():
        prior = [b for b in bs if b["t"][:10] < day]
        if prior:
            out[s] = float(prior[-1]["c"])
    return out


def live_list(day):
    r = load(RESEARCH, {})
    L = r.get("liveTopList") or {}
    if not L.get("pairs") or not L.get("asOf") or L["asOf"] >= day:
        return None, None, "no top list for today yet"
    age = (date.fromisoformat(day) - date.fromisoformat(L["asOf"])).days
    if age > 6:
        return None, None, f"top list is stale (from {L['asOf']})"
    return L["pairs"], L.get("params") or {}, f"top list from {L['asOf']}"


def flatten_leftovers(day):
    """A paper position left from an earlier day (a crashed close): cancel its legs and sell it at the open."""
    pos = {p["symbol"]: p for p in (http("GET", f"{PAPER}/v2/positions") or [])}
    for o in our_orders():
        if o.get("side") != "buy" or o.get("status") != "filled" or o["client_order_id"].startswith(f"{PREFIX}{day}"):
            continue
        if o["symbol"] in pos:
            sell_out(o)


def sell_out(entry):
    """Cancel the entry's open legs, then sell whatever of its shares are still held (market, paper)."""
    for lg in entry.get("legs") or []:
        if lg.get("status") in ("new", "accepted", "held", "partially_filled", "pending_new"):
            try:
                http("DELETE", f"{PAPER}/v2/orders/{lg['id']}")
            except RuntimeError as e:
                print("cancel leg:", e)
    time.sleep(2)
    pos = {p["symbol"]: p for p in (http("GET", f"{PAPER}/v2/positions") or [])}
    held = float(pos.get(entry["symbol"], {}).get("qty") or 0)
    q = min(held, float(entry["filled_qty"]))
    if q > 0:
        http("POST", f"{PAPER}/v2/orders", {"symbol": entry["symbol"], "qty": f"{q:g}", "side": "sell", "type": "market",
                                             "time_in_force": "day", "client_order_id": exit_client_id(entry["client_order_id"])})


def run(max_minutes=350):
    t0 = time.time()
    s = session_today()
    now = et_now()
    if not s:
        output(status="market closed today", day=""); return 0
    if hm(now) < 8 * 60 + 45:
        output(status="too early: the later trigger runs today", day=""); return 0
    day = s["day"]
    last_entry = min(hm(datetime(2000, 1, 1, *LAST_ENTRY_HM)), s["close"][0] * 60 + s["close"][1] - 50)
    if hm(now) >= last_entry:
        output(status="too late to enter today", day=""); return 0
    flatten_leftovers(day)
    if any(o["client_order_id"].startswith(f"{PREFIX}{day}") for o in our_orders(2)):
        output(status="already traded today", day=day); return 0
    top, params, why = live_list(day)
    if not top:
        output(status=why, day=day); return 0
    syms = {r["symbol"] for r in top}
    pcs = prev_closes(syms, day)
    print(f"{day}: watching {len(top)} pairs ({why}): " + ", ".join(r["name"] for r in top))
    status = "no signal from the top list"
    if hm(now) > 9 * 60 + 35:  # missed the first bar: say so, so a late start is never read as a quiet morning
        status += f" (watched only from {now:%H:%M} ET: the run started late)"
    while True:
        now = et_now()
        if hm(now) >= last_entry or time.time() - t0 > max_minutes * 60:
            break
        time.sleep(wake_in(now))                       # 20s after each 5-minute bar closes
        try:
            bars = bars_today(syms, day)
        except Exception as e:  # a data hiccup skips one bar, never the session
            print("bars:", e); continue
        sig = {}
        for r in top:
            st, sym = r["strategy"], r["symbol"]
            b = bars.get(sym) or []
            t = fires_now(st, params.get(st) or {}, b, pcs.get(sym)) if st in params else None
            if t:
                sig[r["pair"]] = (t, b)
        c = choose(top, sig)
        if not c:
            continue
        rank, r, (t, b) = c
        px = b[-1]["c"]
        lv = levels(r["strategy"], params[r["strategy"]], b, pcs.get(r["symbol"]), px)
        if not lv:
            print(f"{r['name']} fired but there's nothing left to gain at {px}: skipped"); continue
        body = order_body(day, r["strategy"], r["symbol"], px, *lv)
        try:
            o = http("POST", f"{PAPER}/v2/orders", body)
            status = f"bought {r['symbol']} ({r['name']}, #{rank} on the list) at about {px}: stop {body['stop_loss']['stop_price']}" + \
                     (f", target {body['take_profit']['limit_price']}" if body.get("take_profit") else ", no target (sold at 15:40)")
            print(status, "| order", o.get("id"), o.get("status"))
        except RuntimeError as e:
            status = f"{r['name']} fired, paper order rejected: {e}"
            print(status)
        break
    output(status=status.replace("\n", " ")[:300], day=day)
    return 0


def close(status="", day=""):
    s = session_today()
    if s:
        stop_at = min(EXIT_HM[0] * 60 + EXIT_HM[1], s["close"][0] * 60 + s["close"][1] - 20)
        wait = (stop_at - hm(et_now())) * 60 + 60 - et_now().second
        if 0 < wait < 3 * 3600:
            print(f"waiting {wait // 60} min for the {stop_at // 60}:{stop_at % 60:02d} ET time exit")
            time.sleep(wait)
        for o in our_orders(2):
            if o.get("side") == "buy" and o.get("status") == "filled" and o["client_order_id"].startswith(f"{PREFIX}{s['day']}"):
                sell_out(o)
        time.sleep(20)
    done, still = reconcile(our_orders(10))
    led = load(OUT, {})
    led.setdefault("trades", [])
    have = {t["entryId"] for t in led["trades"]}
    for cid, t in sorted(done.items(), key=lambda kv: kv[1]["entryAt"] or ""):
        if cid not in have:
            led["trades"].append(dict(t, entryId=cid))
    research = load(RESEARCH, {})
    sim = {p["day"]: p for p in research.get("tickPicks") or []}
    for t in led["trades"]:
        p = sim.get(t["day"])
        if p:
            t["simulated"] = {"symbol": p["symbol"], "strategy": p["strategy"], "retPct": p["retPct"]}
    if day:
        led.setdefault("sessions", {})[day] = status or "ran"
    rets = [t["retPct"] / 100 for t in led["trades"]]
    st = tp.summarize(rets, sessions=len({t["day"] for t in led["trades"]}), position_usd=25.0)
    v, curve = 100.0, [100.0]
    for r in rets:
        v *= 1 + r; curve.append(round(v, 2))
    led.update({
        "schemaVersion": 1, "mode": "PAPER (Alpaca paper account; no real money)",
        "updatedAt": iso(datetime.now(timezone.utc)),
        "what": "Full-speed forward test of the Top-pick 'tick' list: first signal of the session from the 10 best "
                "strategy+stock pairs (ranked on the last 60 sessions with penny-spread costs), one paper bracket order, "
                "stop/target held by Alpaca, sold by 15:40 ET. Real paper fills.",
        "stats": st, "gates": tp.gates(st), "hundred": round(v, 2), "curve": curve[-300:], "openNow": still,
        "trades": led["trades"][-500:],
    })
    led["sessions"] = dict(sorted(led.get("sessions", {}).items())[-400:])
    with open(OUT, "w") as f:
        json.dump(led, f, indent=1); f.write("\n")
    print(json.dumps({"trades": st["trades"], "hundred": led["hundred"], "open": still}))
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "run":
        sys.exit(run())
    if cmd == "wait":
        sys.exit(wait())
    if cmd == "close":
        sys.exit(close(os.environ.get("TRADE_STATUS", ""), os.environ.get("TRADE_DAY", "")))
    print("usage: fast_paper.py run|close|wait"); sys.exit(2)
