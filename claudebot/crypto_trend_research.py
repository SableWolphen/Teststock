#!/usr/bin/env python3
"""Crypto daily-trend HISTORY test on Robinhood costs (board request 2026-12-05: "it doesn't have to be
just Bitcoin, any cryptocurrency you think fits"). Research only; no orders.

Rule (fixed in advance; the one that passed on Bitcoin in claudebot-perp-research.json, without leverage):
  at each UTC daily close, own the coin if the close is above its 50-day average, otherwise hold cash.
  Fills at the NEXT day's open (the live bot acts after the close, not at it).
Costs: Robinhood's measured ~1.9% round trip (0.95% per side, config.json costs.roundTripPct); stress
test doubles it. $17 per trade (25% of the account). Every coin in config.json's universe is tested
separately on Coinbase daily candles since 2019 (or the coin's listing). A coin passes only if:
30+ trades, profit factor >= 1.3 AND a net profit in BOTH 2019-2022 and 2023-now, net profit at doubled
cost, and bootstrap lower bound > $0. Also reported: the one-coin-at-a-time rotation the live desk
would run (strongest close/average among coins in an uptrend). Writes docs/data/claudebot-crypto-trend-research.json.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import perp_lib as P  # noqa: E402

ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "docs", "data", "claudebot-crypto-trend-research.json")
CFG = json.load(open(os.path.join(HERE, "config.json")))
COST_SIDE = CFG["costs"]["roundTripPct"] / 200
USD = 17.0
SMA = 50
START = int(datetime(2019, 1, 1, tzinfo=timezone.utc).timestamp())
SPLIT = "2023-01-01"
UA = {"User-Agent": "teststock-claudebot/1.0"}


def http_json(url):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return json.loads(r.read().decode())
        except Exception:  # noqa: BLE001
            time.sleep(2 * (i + 1))
    return None


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def daily(sym):
    out, t0, end = {}, START, int(time.time()) // 86400 * 86400
    while t0 < end:
        t1 = min(t0 + 300 * 86400, end)
        for t, lo, hi, op, cl, _v in http_json(f"https://api.exchange.coinbase.com/products/{sym}-USD/candles?granularity=86400&start={iso(t0)}&end={iso(t1)}") or []:
            if t0 <= int(t) < t1:
                out[int(t)] = {"t": int(t), "day": iso(int(t))[:10], "o": float(op), "c": float(cl)}
        t0 = t1
        time.sleep(0.25)
    return [out[k] for k in sorted(out)]  # last bar = today's partial day; dropped below


def signals(bars):
    """[(i, want_long)] decided at close of bar i, using closes up to i only."""
    out = []
    for i in range(SMA - 1, len(bars)):
        avg = sum(b["c"] for b in bars[i - SMA + 1: i + 1]) / SMA
        out.append((i, bars[i]["c"] > avg, bars[i]["c"] / avg))
    return out


def backtest(bars, cost):
    trades, pos = [], None
    for i, want, _s in signals(bars):
        if i + 1 >= len(bars):
            break
        nxt = bars[i + 1]
        if want and not pos:
            pos = {"in": nxt["day"], "entry": nxt["o"]}
        elif not want and pos:
            r = (nxt["o"] / pos["entry"]) * (1 - cost) / (1 + cost) - 1
            trades.append({"in": pos["in"], "out": nxt["day"], "retPct": round(100 * r, 2), "pnlUsd": round(USD * r, 3)})
            pos = None
    return trades, pos


def summarize(trades):
    old = P.stats([t["pnlUsd"] for t in trades if t["out"] < SPLIT])
    new = P.stats([t["pnlUsd"] for t in trades if t["out"] >= SPLIT])
    return P.stats([t["pnlUsd"] for t in trades]), old, new


def rotation(data, coins, cost):
    """One coin at a time: when flat, buy the coin in an uptrend with the highest close/average; sell when its trend ends."""
    days = sorted({b["day"] for c in coins for b in data[c]})
    idx = {c: {b["day"]: i for i, b in enumerate(data[c])} for c in coins}
    sig = {c: {data[c][i]["day"]: (w, s) for i, w, s in signals(data[c])} for c in coins}
    trades, pos = [], None
    for d in days[:-1]:
        if pos:
            c = pos["coin"]
            w = sig[c].get(d)
            i = idx[c].get(d)
            if w is not None and not w[0] and i is not None and i + 1 < len(data[c]):
                px = data[c][i + 1]["o"]
                r = (px / pos["entry"]) * (1 - cost) / (1 + cost) - 1
                trades.append({"coin": c, "in": pos["in"], "out": data[c][i + 1]["day"], "retPct": round(100 * r, 2), "pnlUsd": round(USD * r, 3)})
                pos = None
            continue
        best = max(((sig[c][d][1], c) for c in coins if d in sig[c] and sig[c][d][0] and idx[c][d] + 1 < len(data[c])), default=None)
        if best:
            c = best[1]
            nb = data[c][idx[c][d] + 1]
            pos = {"coin": c, "in": nb["day"], "entry": nb["o"]}
    return trades


def main():
    data, rows = {}, []
    for sym in CFG["universe"]:
        bars = daily(sym)[:-1]
        if len(bars) < 300:
            print(sym, "not enough history", len(bars))
            continue
        data[sym] = bars
        trades, open_pos = backtest(bars, COST_SIDE)
        stress, _ = backtest(bars, 2 * COST_SIDE)
        allp, old, new = summarize(trades)
        hold = bars[-1]["c"] / bars[SMA]["c"] - 1
        rec = {"symbol": sym, "firstDay": bars[0]["day"], "all": allp, "2019-2022": old, "2023-now": new,
               "pnlDoubleCostUsd": round(sum(t["pnlUsd"] for t in stress), 2),
               "holdOn17Usd": round(USD * hold, 2), "inUptrendNow": signals(bars)[-1][1],
               "closeVsAveragePct": round(100 * (signals(bars)[-1][2] - 1), 1), "openPaperTrade": open_pos}
        rec["gatePassed"] = bool(allp["trades"] >= 30 and all((p["profitFactor"] or 0) >= 1.3 and p["pnlUsd"] > 0 for p in (old, new))
                                 and rec["pnlDoubleCostUsd"] > 0 and (allp["avgTradeLow95Usd"] or 0) > 0)
        rows.append(rec)
        print(f"{sym:5s} {allp['trades']:3d} tr PF {allp['profitFactor']} ${allp['pnlUsd']:+7.2f} | old PF {old['profitFactor']} ${old['pnlUsd']:+.2f} | new PF {new['profitFactor']} ${new['pnlUsd']:+.2f} | 2x ${rec['pnlDoubleCostUsd']:+.2f} | hold ${rec['holdOn17Usd']:+.2f} | pass {rec['gatePassed']}")
    passed = [r["symbol"] for r in rows if r["gatePassed"]]
    rot = rotation(data, passed, COST_SIDE) if passed else []
    rot_all = rotation(data, list(data), COST_SIDE)
    ra, ro, rn = summarize(rot) if rot else (None, None, None)
    out = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "note": ("RESEARCH ONLY. Daily trend rule (own a coin above its 50-day average, cash below) on Robinhood's ~1.9% round-trip "
                 "crypto cost, next-day-open fills, $17 per trade. Past results do not predict future results."),
        "rule": f"close > {SMA}-day average at the UTC daily close -> own; else cash. Fill at next day's open.",
        "costPerSidePct": round(100 * COST_SIDE, 3),
        "gates": "30+ trades, PF >= 1.3 and net profit in both 2019-2022 and 2023-now, profit at doubled cost, bootstrap lower bound > $0",
        "coins": rows,
        "passed": passed,
        "rotationPassedCoins": {"coins": passed, "all": ra, "2019-2022": ro, "2023-now": rn,
                                "pnlDoubleCostUsd": round(sum(t["pnlUsd"] for t in rotation(data, passed, 2 * COST_SIDE)), 2) if passed else None,
                                "recent": rot[-10:]},
        "rotationAllCoins": {"all": P.stats([t["pnlUsd"] for t in rot_all]), "note": "every coin, no gate (shows the cost of picking badly)"},
    }
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
    print("passed:", passed, "rotation:", ra)


if __name__ == "__main__":
    main()
