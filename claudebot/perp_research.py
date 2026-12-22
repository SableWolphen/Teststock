#!/usr/bin/env python3
"""Bitcoin perpetual-futures HISTORY test (research only; board request 2026-12-05).

Replays every hourly Coinbase BTC-USD bar since 2019 through the same engine the paper desk uses
(claudebot/perp_lib.py): six simple strategies, fixed before looking at results, at 1x / 3x / 10x on
the bot's $17 per-trade size. Funding uses BitMEX XBTUSD's 8-hour funding history when reachable,
otherwise 0.01% per 8 hours. Results are split into older (to 2022) and newer (2023 on) data so a
rule must work in both, then stress-tested with doubled costs.
Writes docs/data/claudebot-perp-research.json. No orders, no account data.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import perp_lib as P  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "data", "claudebot-perp-research.json")
UA = {"User-Agent": "teststock-claudebot/1.0"}
START = int(datetime(2019, 1, 1, tzinfo=timezone.utc).timestamp())
SPLIT = int(datetime(2023, 1, 1, tzinfo=timezone.utc).timestamp())
LEVS = (1, 3, 10)


def http_json(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def coinbase_hourly(start: int) -> list[dict]:
    out = {}
    end = int(time.time()) // 3600 * 3600
    t0 = start
    while t0 < end:
        t1 = min(t0 + 300 * 3600, end)
        for attempt in range(4):
            try:
                rows = http_json(f"https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=3600&start={iso(t0)}&end={iso(t1)}")
                break
            except Exception:  # noqa: BLE001
                time.sleep(2 * (attempt + 1))
        else:
            rows = []
        for t, lo, hi, op, cl, _v in rows:
            if t0 <= int(t) < t1:
                out[int(t)] = {"t": int(t), "o": float(op), "h": float(hi), "l": float(lo), "c": float(cl)}
        t0 = t1
        time.sleep(0.2)
    now = int(time.time())
    return [out[k] for k in sorted(out) if k + 3600 <= now]


def bitmex_funding(start: int) -> tuple[dict, str]:
    """{8h-window-start: rate}. Falls back to a constant if BitMEX is unreachable."""
    rates, i = {}, 0
    try:
        while True:
            rows = http_json(f"https://www.bitmex.com/api/v1/funding?symbol=XBTUSD&count=500&start={i}&startTime={iso(start)[:19]}")
            if not rows:
                break
            for r in rows:
                ts = int(datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00")).timestamp())
                rates[ts] = float(r["fundingRate"])
            i += len(rows)
            if len(rows) < 500:
                break
            time.sleep(1.2)
        if len(rates) > 100:
            return rates, f"BitMEX XBTUSD 8-hour funding history ({len(rates)} periods)"
    except Exception as e:  # noqa: BLE001
        print("funding fetch failed:", e)
    return {}, "constant 0.01% per 8 hours (BitMEX history unreachable)"


def hourly_rates(bars, funding):
    """Rate in force for each hour: the next scheduled funding payment's rate (paid at or after the hour)."""
    if not funding:
        return [P.DEFAULT_FUNDING_8H] * len(bars)
    ts = sorted(funding)
    out, j = [], 0
    for b in bars:
        while j < len(ts) and ts[j] < b["t"] + 3600:
            j += 1
        out.append(funding[ts[j]] if j < len(ts) else funding[ts[-1]])
    return out


def simulate(bars, rates, strategy, lev, cost, extra):
    st = P.new_state()
    hc, dc = [], []
    for b, rate in zip(bars, rates):
        hc.append(b["c"])
        dclose = P.is_day_close(b["t"])
        if dclose:
            dc.append(b["c"])
        P.step(strategy, lev, st, b, hc[-60:], dc[-60:], dclose, funding_8h=rate, cost=cost, extra_funding_8h=extra)
    if st["pos"]:
        P._close(st, bars[-1]["t"], bars[-1]["c"], "end of data", cost)
    return st["trades"]


def period(trades, lo, hi):
    return P.stats([x["pnlUsd"] for x in trades if lo <= x["out"] < hi])


def main():
    bars = coinbase_hourly(START)
    if len(bars) < 20000:
        raise SystemExit(f"only {len(bars)} hourly bars; not enough history")
    funding, fsrc = bitmex_funding(START)
    rates = hourly_rates(bars, funding)
    end = bars[-1]["t"] + 3600
    last90 = end - 90 * 86400
    rows = []
    for s, name in P.STRATEGIES.items():
        for lev in LEVS:
            base = simulate(bars, rates, s, lev, P.COST_SIDE, 0.0)
            stress = simulate(bars, rates, s, lev, 2 * P.COST_SIDE, P.DEFAULT_FUNDING_8H)
            allp = P.stats([x["pnlUsd"] for x in base])
            old, new = period(base, 0, SPLIT), period(base, SPLIT, end)
            rec = {"id": f"{s}_{lev}x", "strategy": s, "name": name, "leverage": lev,
                   "all": allp, "to-2022": old, "2023-now": new, "last-90d": period(base, last90, end),
                   "pnlDoubleCostUsd": round(sum(x["pnlUsd"] for x in stress), 2),
                   "liquidations": sum(1 for x in base if x["why"] == "liquidated"),
                   "fundingPaidUsd": round(sum(x["funding"] for x in base), 2)}
            pf_ok = all((p["profitFactor"] or 0) >= 1.3 and p["pnlUsd"] > 0 for p in (old, new))
            rec["gatePassed"] = bool(allp["trades"] >= 30 and pf_ok and rec["pnlDoubleCostUsd"] > 0
                                     and (allp["avgTradeLow95Usd"] or 0) > 0 and rec["liquidations"] == 0)
            rows.append(rec)
            print(f"{rec['id']:16s} all {allp['trades']:5d} tr PF {allp['profitFactor']} ${allp['pnlUsd']:+9.2f} | old PF {old['profitFactor']} new PF {new['profitFactor']} | 2x ${rec['pnlDoubleCostUsd']:+9.2f} | liq {rec['liquidations']}")
    spot = (bars[-1]["c"] / bars[0]["c"] - 1)
    out = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "note": ("RESEARCH ONLY. Bitcoin perpetual futures replayed on hourly Coinbase BTC-USD bars through the paper desk's engine. "
                 "Perpetuals use leverage, which the live rules forbid, and the bot has no perpetuals order tool: a rule that passes "
                 "becomes a board proposal, never a live switch."),
        "dataSource": {"prices": "Coinbase BTC-USD hourly candles", "firstBar": iso(bars[0]["t"]), "lastBar": iso(bars[-1]["t"]),
                       "bars": len(bars), "funding": fsrc},
        "assumptions": {"marginPerTradeUsd": P.MARGIN_USD, "costPerSidePct": 100 * P.COST_SIDE,
                        "stress": "costs doubled and an extra 0.01% per 8 hours charged against every position",
                        "maintenanceMarginPct": 100 * P.MAINT, "feeNote": "Robinhood's perpetual fee is unknown here; 0.10% per side is an assumption."},
        "gates": "30+ trades, profit factor >= 1.3 AND net profit in BOTH to-2022 and 2023-now, net profit with doubled costs, bootstrap lower bound > $0, zero liquidations",
        "baselines": {"noTradeUsd": 0.0, "spotHoldPct": round(100 * spot, 1),
                      "spotHoldOn17Usd": round(P.MARGIN_USD * spot, 2)},
        "results": rows,
        "passed": [r["id"] for r in rows if r["gatePassed"]],
    }
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
    print("passed:", out["passed"] or "none")


if __name__ == "__main__":
    main()
