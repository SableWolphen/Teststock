#!/usr/bin/env python3
"""Bitcoin perpetual-futures PAPER desk (board request 2026-12-05). Paper only, around the clock.

Runs hourly inside the free crypto signal workflow. Every closed hourly Coinbase BTC-USD bar goes
through the same engine as the history test (claudebot/perp_lib.py): six strategies at 1x and 3x, $17
pretend margin each, 0.10% per side assumed cost plus funding (BitMEX XBTUSD's current rate when
reachable, else 0.01% per 8 hours). A no-trade baseline sits on the leaderboard.

Not eligible for the 2026-11-06 "switch on whatever wins" order: perpetuals use leverage, which the
live rules forbid, and the bot has no perpetuals order tool. Passing the gates only creates a board
proposal. Writes docs/data/claudebot-perp-paper.json. Places no orders and reads no account data.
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
OUT = os.path.join(ROOT, "docs", "data", "claudebot-perp-paper.json")
UA = {"User-Agent": "teststock-claudebot/1.0"}
LEVS = (1, 3)
GATES = {"trades": 30, "days": 20, "profitFactor": 1.3}


def http_json(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def fetch(granularity: int, n: int) -> list[dict]:
    out = {}
    end = int(time.time()) // granularity * granularity
    while len(out) < n:
        start = end - 300 * granularity
        rows = http_json(f"https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity={granularity}&start={iso(start)}&end={iso(end)}")
        if not rows:
            break
        for t, lo, hi, op, cl, _v in rows:
            out[int(t)] = {"t": int(t), "o": float(op), "h": float(hi), "l": float(lo), "c": float(cl)}
        end = start
        time.sleep(0.25)
    now = int(time.time())
    return [out[k] for k in sorted(out) if k + granularity <= now][-n:]  # closed bars only


def funding_rate() -> tuple[float, str]:
    try:
        r = http_json("https://www.bitmex.com/api/v1/instrument?symbol=XBTUSD&columns=fundingRate")
        return float(r[0]["fundingRate"]), "BitMEX XBTUSD current"
    except Exception:  # noqa: BLE001
        return P.DEFAULT_FUNDING_8H, "default 0.01%/8h"


def variants():
    return {f"{s}_{lev}x": {"strategy": s, "lev": lev, "name": f"{n} ({lev}x)"} for s, n in P.STRATEGIES.items() for lev in LEVS}


def empty_ledger():
    return {"schemaVersion": 1, "mode": "paper",
            "note": ("PAPER ONLY Bitcoin perpetual-futures desk: $17 pretend margin per trade at 1x and 3x, 0.10%/side assumed cost "
                     "plus funding, hourly Coinbase BTC-USD bars. Not eligible for automatic live promotion (leverage is banned live; "
                     "no perpetuals order tool). Passing the gates only creates a board proposal."),
            "liveEligible": False, "startedAt": None, "lastBar": None,
            "variants": {k: {**v, **P.new_state()} for k, v in variants().items()}, "runs": [], "leaderboard": []}


def process(led: dict, hourly: list[dict], daily: list[dict], rate: float) -> list[str]:
    """Feed every closed hourly bar newer than led['lastBar'] through each variant. Idempotent per bar."""
    last = led.get("lastBar") or 0
    new = [b for b in hourly if b["t"] > last]
    if not last:
        new = new[-1:]  # first run starts now; no back-filled trades
    events = []
    for b in new:
        idx = next(i for i, x in enumerate(hourly) if x["t"] == b["t"])
        hc = [x["c"] for x in hourly[max(0, idx - 59): idx + 1]]
        bar_end = b["t"] + 3600
        dc = [d["c"] for d in daily if d["t"] + 86400 <= bar_end][-60:]
        for k, v in led["variants"].items():
            ev = P.step(v["strategy"], v["lev"], v, b, hc, dc, P.is_day_close(b["t"]), funding_8h=rate)
            events += [f"{k}: {e} @ {b['c']:.0f}" for e in ev]
        led["lastBar"] = b["t"]
        led["startedAt"] = led.get("startedAt") or iso(b["t"])
    return events


def leaderboard(led: dict, mark: float | None) -> list[dict]:
    rows = [{"id": "notrade", "name": "No trade (baseline to beat)", "trades": 0, "pnlUsd": 0.0, "profitFactor": None,
             "openPnlUsd": 0.0, "days": 0, "gatePassed": False}]
    for k, v in led["variants"].items():
        s = P.stats([x["pnlUsd"] for x in v["trades"]])
        days = len({x["out"] // 86400 for x in v["trades"]})
        op = 0.0
        p = v.get("pos")
        if p and mark:
            op = round(max(-p["margin"], p["notional"] * p["dir"] * (mark / p["entry"] - 1) - P.COST_SIDE * p["notional"] * 2 - p["funding"]), 2)
        ok = (s["trades"] >= GATES["trades"] and days >= GATES["days"] and (s["profitFactor"] or 0) >= GATES["profitFactor"]
              and (s["avgTradeLow95Usd"] or 0) > 0 and not any(x["why"] == "liquidated" for x in v["trades"]))
        rows.append({"id": k, "name": v["name"], **s, "days": days, "openPnlUsd": op,
                     "open": (("long" if p["dir"] > 0 else "short") if p else None), "gatePassed": ok})
    return sorted(rows, key=lambda r: -(r["pnlUsd"] + r.get("openPnlUsd", 0)))


def main():
    try:
        led = json.load(open(OUT))
    except Exception:  # noqa: BLE001
        led = empty_ledger()
    hourly = fetch(3600, 300)
    daily = fetch(86400, 120)
    rate, rsrc = funding_rate()
    events = process(led, hourly, daily, rate)
    led["leaderboard"] = leaderboard(led, hourly[-1]["c"] if hourly else None)
    led["funding"] = {"rate8h": rate, "source": rsrc}
    led["updatedAt"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    led["runs"] = (led.get("runs") or [])[-199:] + [{"t": led["updatedAt"], "events": events}]
    with open(OUT, "w") as f:
        json.dump(led, f, indent=1)
    print("\n".join(events) or "no events")


if __name__ == "__main__":
    main()
