#!/usr/bin/env python3
"""Gap-down day-trade desk (built OFF, board 2026-12-11: "Build it", kept switched off until its test passes).

Rule: a fund that opens at least 1% below yesterday's close tends to win back part of the drop during the
day. At the first hourly run (9:44 ET) buy one fund that gapped down and is still below yesterday's close;
sell at a later run when it is back at yesterday's close (target), 1% below the buy price (stop), or at
the last run before the close (2:44 CT). One position, one trade a day, never held overnight.

Robinhood rests stop orders only for whole shares and this account buys fractions, so the stop is checked
at the hourly runs. The paper desk tests exactly that version as "gaplive" (daytrade_backtest.py).

  python3 claudebot/gap_bot.py plan facts.json      -> {"actions": [...]} (first action is the one to do)
  python3 claudebot/gap_bot.py open  --symbol SMH --price 280.1 --usd 16.2 --qty 0.0578 --prev-close 284.0
  python3 claudebot/gap_bot.py close --price 283.9 --reason target
  python3 claudebot/gap_bot.py ready                -> go-live check on the paper record (never switches it on)

facts: {"now": ISO, "accountValue": 65.4, "buyingPower": 9.2,
        "symbols": {"SMH": {"open": 279.0, "prevClose": 284.0, "price": 280.1, "heldQty": 0}}}
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CONFIG = os.path.join(HERE, "gap_config.json")
LEDGER = os.path.join(ROOT, "docs", "data", "claudebot-gap-ledger.json")
PAPER = os.path.join(ROOT, "docs", "data", "claudebot-daytrade-paper.json")
BACKTEST = os.path.join(ROOT, "docs", "data", "claudebot-daytrade-backtest.json")
ET = ZoneInfo("America/New_York")
COST_PER_SIDE_PCT = 0.03          # same as daytrade_backtest.COST


def load(p, d=None):
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return d


def save(p, obj):
    with open(p + ".tmp", "w") as f:
        json.dump(obj, f, indent=1); f.write("\n")
    os.replace(p + ".tmp", p)


def ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def hm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def plan(facts, cfg, led, risk_state=None):
    """Exits first; then at most one entry a day. risk_state (governor loss limits) blocks entries only."""
    none = lambda why: {"actions": [{"do": "none", "reason": why}]}
    now = ts(facts["now"]); et = now.astimezone(ET); t = et.hour * 60 + et.minute
    day = et.date().isoformat()
    syms = facts.get("symbols") or {}
    pos = led.get("open")
    x, e, r = cfg["exit"], cfg["entry"], cfg["risk"]
    if pos:
        s = syms.get(pos["symbol"])
        if not s or s.get("price") is None:
            return {"actions": [{"do": "need_symbol", "symbol": pos["symbol"]}]}
        held = float(s.get("heldQty") or 0)
        if held <= 0:
            return {"actions": [{"do": "reconcile", "reason": f"ledger holds {pos['symbol']} but Robinhood shows none: find the fill and record it with `close`"}]}
        px = float(s["price"]); qty = f"{min(held, float(pos['qty'])):.6f}"
        sell = lambda why, reason: {"actions": [{"do": "sell", "symbol": pos["symbol"], "quantity": qty, "reason": reason, "why": why}]}
        if px <= float(pos["stopPrice"]):
            return sell(f"price {px} at or below the stop {pos['stopPrice']}", "stop")
        if px >= float(pos["target"]):
            return sell(f"price {px} back at yesterday's close {pos['target']}", "target")
        if t >= hm(x["sellByET"]) or ts(pos["enteredAt"]).astimezone(ET).date().isoformat() < day:
            return sell("last run of the day: never held overnight", "time")
        return none(f"holding {pos['symbol']}: stop {pos['stopPrice']}, target {pos['target']}, sells by {x['sellByET']} ET")
    if not cfg.get("enabled"):
        return none("gap desk is switched off (paper testing; board approval needed to go live)")
    if not (cfg.get("boardApproval") or {}).get("approvalId"):
        return none("gap desk has no recorded board approval")
    if any(tr.get("day") == day for tr in led.get("trades") or []):
        return none("already traded today (one gap trade a day)")
    lo, hi = (hm(v) for v in e["buyWindowET"])
    if not lo <= t <= hi:
        return none(f"outside the buy window {e['buyWindowET'][0]}-{e['buyWindowET'][1]} ET")
    if risk_state is not None:
        sys.path.insert(0, HERE)
        import governor
        why = governor.buy_brake(risk_state, float(facts.get("accountValue") or 0), now)
        if why:
            return none("paused by loss limits: " + "; ".join(why))
    for sym in cfg["symbols"]:
        s = syms.get(sym) or {}
        o, pc, px = s.get("open"), s.get("prevClose"), s.get("price")
        if not all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in (o, pc, px)):
            continue
        if o <= pc * (1 - e["gapPct"] / 100) and px < pc:
            av, bp = float(facts.get("accountValue") or 0), float(facts.get("buyingPower") or 0)
            size = round(min(av * min(r["positionPctOfAccount"], 25) / 100, bp - r["minBuyingPowerAfterUsd"]), 2)
            if size < r["minPositionUsd"]:
                return none(f"{sym} gapped down {100 * (o / pc - 1):.1f}% but there is not enough free cash")
            return {"actions": [{"do": "buy", "symbol": sym, "dollarAmount": f"{size:.2f}", "prevClose": pc,
                                 "stopPrice": round(px * (1 - x["stopPct"] / 100), 2), "target": pc,
                                 "why": f"{sym} opened {100 * (o / pc - 1):.1f}% below yesterday's close and is still below it"}]}
    return none("no fund gapped down 1% or more today")


def ready(paper=None, bt=None, cfg=None, seed=7):
    """Go-live check for the live-timing paper record. Reports only; never edits the config."""
    cfg = cfg or load(CONFIG, {}); g = cfg["goLive"]
    paper = paper if paper is not None else (load(PAPER, {}) or {})
    tr = ((paper.get("strategies") or {}).get(g["paperStrategy"]) or {}).get("trades") or []
    rets = [float(x["retPct"]) for x in tr]
    days = sorted({x["day"] for x in tr})
    pf = lambda v: (sum(a for a in v if a > 0) / -sum(a for a in v if a < 0)) if any(a < 0 for a in v) else (math.inf if v else 0)
    doubled = [v - 2 * COST_PER_SIDE_PCT for v in rets]
    by_day = [[float(x["retPct"]) for x in tr if x["day"] == d] for d in days]
    rnd = random.Random(seed); means = []
    for _ in range(2000 if by_day else 0):                      # resample whole days: same-day trades move together
        pick = [v for d in (rnd.choice(by_day) for _ in by_day) for v in d]
        means.append(sum(pick) / len(pick))
    means.sort()
    lb = means[int(0.05 * len(means))] if means else None
    hist = next((row for row in (bt if bt is not None else (load(BACKTEST, {}) or {})).get("all", []) if row.get("strategy") == g["paperStrategy"]), None)
    hist_avg = ((hist or {}).get("test") or {}).get("avgTradePct")
    checks = {
        f"{g['minTrades']}+ paper trades": len(tr) >= g["minTrades"],
        f"{g['minSessions']}+ trading days with trades": len(days) >= g["minSessions"],
        f"profit factor {g['minProfitFactor']}+": pf(rets) >= g["minProfitFactor"],
        "still profits with doubled costs": (sum(doubled) > 0) if g.get("doubledCostsMustProfit") else True,
        "day-resampled lower bound above 0": lb is not None and lb > g["bootstrapLowerBoundAbove"],
        "2025-now history test profits": (hist_avg is not None and hist_avg > 0) if g.get("historyTestMustProfit") else True,
    }
    return {"strategy": g["paperStrategy"], "trades": len(tr), "sessions": len(days), "avgPct": round(sum(rets) / len(rets), 3) if rets else None,
            "profitFactor": None if not rets else (round(pf(rets), 2) if math.isfinite(pf(rets)) else "no losses"),
            "lowerBoundAvgPct": None if lb is None else round(lb, 3), "historyTestAvgPct": hist_avg,
            "checks": checks, "passes": all(checks.values()),
            "note": "Passing does not switch the desk on; real money needs the board's yes."}


def main(argv=None):
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("facts")
    p = sub.add_parser("open"); p.add_argument("--symbol", required=True); p.add_argument("--price", type=float, required=True)
    p.add_argument("--usd", type=float, required=True); p.add_argument("--qty", type=float, required=True); p.add_argument("--prev-close", type=float, required=True)
    p = sub.add_parser("close"); p.add_argument("--price", type=float, required=True); p.add_argument("--reason", required=True)
    sub.add_parser("ready")
    a = ap.parse_args(argv)
    cfg = load(CONFIG, {})
    led = load(LEDGER) or {"schemaVersion": 1, "mode": "live", "open": None, "trades": [], "runs": []}
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    if a.cmd == "plan":
        sys.path.insert(0, HERE)
        import governor
        print(json.dumps(plan(load(a.facts), cfg, led, governor.load(governor.STATE_FILE, {}) or {}), indent=1)); return 0
    if a.cmd == "ready":
        print(json.dumps(ready(), indent=1)); return 0
    if a.cmd == "open":
        if led.get("open"):
            print("ERROR: a gap position is already open", file=sys.stderr); return 2
        led["open"] = {"symbol": a.symbol.upper(), "entryPrice": a.price, "usd": round(a.usd, 2), "qty": round(a.qty, 6), "target": a.prev_close,
                       "stopPrice": round(a.price * (1 - cfg["exit"]["stopPct"] / 100), 2), "enteredAt": now}
        led.setdefault("runs", []).append({"t": now, "action": "buy", "detail": f"{a.symbol.upper()} ${a.usd:.2f} at {a.price}"})
    else:
        P = led.get("open")
        if not P:
            print("ERROR: no gap position open", file=sys.stderr); return 2
        ret = a.price / P["entryPrice"] - 1
        led.setdefault("trades", []).append({**P, "day": ts(P["enteredAt"]).astimezone(ET).date().isoformat(), "exitPrice": a.price, "exitedAt": now,
                                             "retPct": round(100 * ret, 3), "pnlUsd": round(P["usd"] * ret, 2), "reason": a.reason})
        led["open"] = None
        led.setdefault("runs", []).append({"t": now, "action": "sell", "detail": f"{P['symbol']} at {a.price} ({100 * ret:+.2f}%): {a.reason}"})
    led["runs"] = led["runs"][-60:]
    save(LEDGER, led)
    return 0


if __name__ == "__main__":
    sys.exit(main())
