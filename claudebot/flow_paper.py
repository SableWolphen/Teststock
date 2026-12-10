#!/usr/bin/env python3
"""Flow desk, cheap-stock lane: PAPER ONLY (board, 2026-12-10: "make it real", option 2).

The "Flow Bot" idea from a TikTok replay the board shared: buy calls when a stock shows unusual
activity, graded by a scorer, sold by take-profit / stop / time. A one-year test on 14 big-tech names
(modeled option prices, real stock bars) made a profit factor of only 1.10, and those contracts cost
$234-$7,766, far beyond this account. So this lane points the same signal at stocks priced $25 or less,
where a near-the-price call fits the options desk's budget, and tests it forward at real quotes.

Runs after each close in GitHub (free). NEVER places an order. One pretend contract per signal:
  listener  today's volume >= 1.8x its 20-day average AND the stock closed up 1.5% or more, price $3-$25,
            20-day average dollar volume >= $5M (no thin names). (No options-flow feed exists here: the
            volume surge stands in for "unusual flow".)
  grader    0-1 score: volume surge 35%, above the 50-day average 25%, 20-day momentum 25%, RSI(14) < 75 15%.
            Buys at 0.55 or higher, best grades first.
  filter    at most 3 open, one per stock
  sizer     the call within 3% of the price, nearest 30 days, costing <= $50 at the ASK with fees
            (cheapstock_paper.pick). No such call: no trade.
  exit      checked each evening at the BID: +60% take profit, -40% stop, 10 trading days, or 5 days to expiry.
Fees $0.05/contract each way. Writes docs/data/claudebot-flow-paper.json.

Real money is NOT automatic. The ledger reports `readiness` against the board's standing bar
(30+ closed paper trades over 20+ sessions, profit factor >= 1.3, still profitable with doubled costs);
even then it needs the board's approval, a live rule in optbuy_bot.py, and the risk governor's caps.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "docs", "data", "claudebot-flow-paper.json")
_s = importlib.util.spec_from_file_location("cheapstock_paper", os.path.join(HERE, "cheapstock_paper.py"))
cs = importlib.util.module_from_spec(_s); _s.loader.exec_module(cs)
dp = cs.dp

KEY = "flow_cheap"
NAME = "Flow cheap-stock calls (volume surge on an up day, graded; call near the price for $50 or less)"
RULES = {"minVolRatio": 1.8, "minUpPct": 1.5, "minPx": 3.0, "maxPx": 25.0, "minDollarVol": 5_000_000,
         "minGrade": 0.55, "maxOpen": 3, "takeProfitPct": 60, "stopPct": 40, "maxHoldDays": 10, "exitAtDte": 5}
BAR = {"minTrades": 30, "minSessions": 20, "minProfitFactor": 1.3}


def grade(bars):
    """bars = [(day, close, volume), ...] oldest first, at least 51. Returns (grade, info) or (None, why)."""
    c = [x[1] for x in bars]; v = [x[2] for x in bars]
    if len(c) < 51 or c[-2] <= 0:
        return None, "short history"
    avgv = sum(v[-21:-1]) / 20
    if avgv <= 0:
        return None, "no volume"
    vr, chg = v[-1] / avgv, c[-1] / c[-2] - 1
    dollar = sum(c[i] * v[i] for i in range(-21, -1)) / 20
    if not (RULES["minPx"] <= c[-1] <= RULES["maxPx"]):
        return None, "price"
    if dollar < RULES["minDollarVol"]:
        return None, "thin"
    if vr < RULES["minVolRatio"] or chg * 100 < RULES["minUpPct"]:
        return None, "no surge"
    sma50 = sum(c[-50:]) / 50
    mom20 = c[-1] / c[-21] - 1
    g = [max(0.0, c[i] - c[i - 1]) for i in range(-14, 0)]; l = [max(0.0, c[i - 1] - c[i]) for i in range(-14, 0)]
    rsi = 100 - 100 / (1 + sum(g) / max(sum(l), 1e-9))
    sc = (0.35 * min(1.0, (vr - 1.8) / 2.2 + 0.3) + 0.25 * (1 if c[-1] > sma50 else 0.2)
          + 0.25 * max(0.0, min(1.0, 0.5 + mom20 * 4)) + 0.15 * (1 if rsi < 75 else 0.3))
    return round(min(1.0, sc), 2), {"volRatio": round(vr, 2), "upPct": round(chg * 100, 2), "rsi14": round(rsi, 1),
                                    "aboveSma50": c[-1] > sma50, "mom20Pct": round(mom20 * 100, 1)}


def stats(t, cost_mult=1.0):
    pnl = [x["pnlUsd"] - (cost_mult - 1) * 2 * dp.FEE for x in t]
    w = [p for p in pnl if p > 0]; l = [p for p in pnl if p <= 0]
    return {"trades": len(t), "wins": len(w), "winRatePct": round(100 * len(w) / len(t), 1) if t else None,
            "pnlUsd": round(sum(pnl), 2), "avgRetPct": round(sum(x["retPct"] for x in t) / len(t), 1) if t else None,
            "profitFactor": round(sum(w) / -sum(l), 2) if l and sum(l) < 0 else None}


def step(led, bars_by_sym, today, universe, picker=None, quoter=None):
    """One evening. bars_by_sym = {sym: [(day, close, volume), ...]}. Exits first, then entries."""
    picker = picker or cs.pick; quoter = quoter or cs.quote
    st = led["strategies"].setdefault(KEY, {"name": NAME, "open": {}, "trades": []})
    made, last = [], None
    days = sorted({b[-1][0] for b in bars_by_sym.values() if b})
    day = days[-1] if days else None
    if not day or (led.get("lastDay") and day <= led["lastDay"]):
        return led
    # exits (checked at the bid)
    for s, pos in list(st["open"].items()):
        bars = bars_by_sym.get(s) or []
        if not bars or bars[-1][0] <= pos["in"]:
            continue
        d = [x[0] for x in bars]; c = bars[-1][1]
        bid, _ = quoter(pos["symbol"])
        held = sum(1 for z in d if pos["in"] < z <= bars[-1][0])
        dte = (datetime.strptime(pos["expiration"], "%Y-%m-%d").date() - datetime.strptime(bars[-1][0], "%Y-%m-%d").date()).days
        ret = bid / pos["ask"] - 1 if pos["ask"] else 0
        why = ("take profit" if ret * 100 >= RULES["takeProfitPct"] else "stop" if ret * 100 <= -RULES["stopPct"]
               else "expiry near" if dte <= RULES["exitAtDte"] else "time" if held >= RULES["maxHoldDays"] else None)
        if not why:
            continue
        if bid <= 0 and why != "stop":
            made.append(f"{pos['symbol']} wanted to sell ({why}) but the bid is 0; retries next evening"); continue
        pnl = round((bid - pos["ask"]) * 100 - 2 * dp.FEE, 2)
        st["trades"].append({**pos, "out": bars[-1][0], "exitBid": bid, "why": why, "pnlUsd": pnl,
                             "retPct": round(100 * ret, 1), "stockRetPct": round(100 * (c / pos["stockPx"] - 1), 2), "days": held})
        del st["open"][s]; made.append(f"sold {pos['symbol']} {why} {pnl:+.2f}")
    # entries
    sigs = []
    for s in universe:
        bars = bars_by_sym.get(s) or []
        if not bars or bars[-1][0] != day:
            continue
        g, info = grade(bars)
        if g is not None:
            sigs.append((g, s, info, bars[-1][1]))
    sigs.sort(key=lambda x: (-x[0], x[1]))
    passed = sum(1 for g, *_ in sigs if g < RULES["minGrade"]); full = nofit = 0
    for g, s, info, px in sigs:
        if g < RULES["minGrade"]:
            continue
        if s in st["open"]:
            continue
        if len(st["open"]) >= RULES["maxOpen"]:
            full += 1; continue
        opt = picker(s, px, today)
        if not opt:
            nofit += 1; continue
        st["open"][s] = {**opt, "in": day, "stockPx": px, "underlying": s, "grade": g, **info}
        made.append(f"bought {opt['symbol']} at {opt['ask']} (grade {g})")
    if sigs:
        made.append(f"{len(sigs)} alert{'s' if len(sigs) != 1 else ''}")
    for n, txt in ((passed, "graded below 0.55"), (full, "skipped: 3 already open"), (nofit, "no call within 3% for $50 or less")):
        if n:
            made.append(f"{n} {txt}")
    led["lastDay"] = day
    lq = cs.live_quote_ok(cs.load_cfg())
    lv = [x for x in st["trades"] if x.get("bid") is not None and lq(float(x["bid"]), float(x["ask"]))]
    sessions = len({x["in"] for x in st["trades"]} | {x["out"] for x in st["trades"]})
    main, dbl = stats(st["trades"]), stats(st["trades"], 2.0)
    led["leaderboard"] = [{"id": KEY, "name": NAME, **main, "open": len(st["open"])},
                          {"id": KEY + "_livequote", "name": "of which the live desk's quote filters would also have bought", **stats(lv), "open": None}]
    checks = {"trades": main["trades"] >= BAR["minTrades"], "sessions": sessions >= BAR["minSessions"],
              "profitFactor": (main["profitFactor"] or 0) >= BAR["minProfitFactor"], "doubledCosts": dbl["pnlUsd"] > 0}
    led["readiness"] = {"bar": BAR, "sessions": sessions, "doubledCostPnlUsd": dbl["pnlUsd"], "checks": checks,
                        "meetsBar": all(checks.values()),
                        "note": "Meeting the bar makes this a candidate for the board, not a live trade."}
    led["updatedAt"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    led["runs"] = (led.get("runs", []) + [{"t": led["updatedAt"], "day": day, "detail": ", ".join(made) or "no alerts"}])[-60:]
    return led


def new_ledger():
    return {"schemaVersion": 1, "mode": "paper", "lastDay": None, "rules": RULES,
            "note": "PAPER ONLY. Flow Bot idea on stocks priced $3-$25: volume surge on an up day, graded, call within 3% of the price for $50 or less. Never places orders.",
            "strategies": {KEY: {"name": NAME, "open": {}, "trades": []}}, "runs": []}


def fetch_bars(universe, start, headers):
    """Daily bars with volume for many symbols, 100 per request (SIP, else IEX)."""
    out = {}
    end = (datetime.now(timezone.utc) - timedelta(minutes=16)).strftime("%Y-%m-%dT%H:%M:%SZ")   # free plan: SIP needs 15+ min old data
    for feed in ("sip", "iex"):
        try:
            for i in range(0, len(universe), 100):
                chunk = ",".join(universe[i:i + 100]); tok = None
                while True:
                    url = (f"https://data.alpaca.markets/v2/stocks/bars?symbols={chunk}&timeframe=1Day&start={start}&end={end}"
                           f"&adjustment=split&feed={feed}&limit=10000" + (f"&page_token={tok}" if tok else ""))
                    d = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60).read())
                    for s, bs in (d.get("bars") or {}).items():
                        out.setdefault(s, []).extend((b["t"][:10], float(b["c"]), float(b["v"])) for b in bs)
                    tok = d.get("next_page_token")
                    if not tok:
                        break
            return out, feed
        except Exception as e:  # noqa: BLE001
            print(f"{feed} bars failed:", str(e)[:120], file=sys.stderr); out = {}
    return out, None


def main():
    dp.H = {"APCA-API-KEY-ID": os.environ["ALPACA_API_KEY"], "APCA-API-SECRET-KEY": os.environ["ALPACA_API_SECRET"], "User-Agent": "teststock"}
    universe = list(json.load(open(os.path.join(HERE, "optbuy_config.json")))["scanUniverse"])
    try:
        scan = json.load(open(os.path.join(os.path.dirname(HERE), "docs", "data", "claudebot-optbuy-scan.json")))
        universe += [x for x in scan.get("discovered") or [] if x not in universe]
    except Exception as e:  # noqa: BLE001
        print("scan file unavailable, fixed list only:", e, file=sys.stderr)
    try:
        led = json.load(open(OUT))
    except Exception:  # noqa: BLE001
        led = new_ledger()
    today = datetime.now(timezone.utc).date()
    bars, feed = fetch_bars(universe, (today - timedelta(days=120)).isoformat(), dp.H)
    if not bars:
        print("no bars: nothing recorded"); return
    for s in bars:
        bars[s].sort()
    led = step(led, bars, today, universe)
    led["feed"] = feed
    json.dump(led, open(OUT, "w"), indent=1)
    print(led["runs"][-1]["detail"] if led.get("runs") else "nothing new")


if __name__ == "__main__":
    main()
