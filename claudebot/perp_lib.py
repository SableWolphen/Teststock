#!/usr/bin/env python3
"""Shared engine for the Bitcoin perpetual-futures PAPER desk and its history research.

PAPER/RESEARCH ONLY. Perpetuals use leverage, which ClaudeBot's live rules forbid (no margin, no
leverage), and the Robinhood tools the bot uses have no perpetuals order tool. Nothing here can place
an order; a strategy that passes every gate becomes a proposal to the board, never a live switch.

One engine runs both the history test and the forward paper desk, so paper tests exactly what the
history tested. Each closed hourly bar:
  1. an open position accrues funding (longs pay the rate, shorts receive it; rate is per 8 hours),
  2. liquidation is checked against the bar's worst price (isolated margin, 0.5% maintenance),
  3. stop / target are checked (stop first: conservative),
  4. the strategy decides at the bar's close using only data up to that close (no look-ahead).
Costs: COST_SIDE of notional on entry and on exit (fee + half the bid/ask). Robinhood's perpetual fee
is not known here, so 0.10% per side is an assumption; the stress test doubles it and adds funding.
"""
from __future__ import annotations

MARGIN_USD = 17.0          # the bot's per-trade size: 25% of a ~$68 account
MAINT = 0.005              # maintenance margin as a share of notional
COST_SIDE = 0.001          # assumed fee + half-spread per side
DEFAULT_FUNDING_8H = 0.0001  # 0.01% per 8 hours, the common baseline

STRATEGIES = {
    "trend3h": "Follow the 3-hour trend (always in, flips long/short)",
    "dip1h": "Buy a 1.5% hourly drop, 2% stop / 2% target, out after 4 hours",
    "sma50": "Daily trend: long above the 50-day average, short below",
    "sma50long": "Daily trend, long only: long above the 50-day average, cash below",
    "donchian20": "Breakout: long a 20-day high, short a 20-day low, exit on a 10-day reversal",
    "hold": "Just hold long (re-enter after any liquidation)",
}


def decide(strategy: str, pos_dir: int, hcloses: list[float], dcloses: list[float], day_close: bool, age: int):
    """Target direction: +1 long, -1 short, 0 flat, None = no change. Uses only data up to now."""
    c = hcloses[-1]
    if strategy == "hold":
        return 1
    if strategy == "trend3h":
        if len(hcloses) < 4:
            return None
        return 1 if c > sum(hcloses[-4:-1]) / 3 else -1
    if strategy == "dip1h":
        if pos_dir:
            return 0 if age >= 4 else None
        if len(hcloses) >= 2 and c / hcloses[-2] - 1 <= -0.015:
            return 1
        return None
    if not day_close:
        return None
    d = dcloses
    if strategy in ("sma50", "sma50long"):
        if len(d) < 50:
            return None
        above = d[-1] > sum(d[-50:]) / 50
        return 1 if above else (-1 if strategy == "sma50" else 0)
    if strategy == "donchian20":
        if len(d) < 21:
            return None
        x = d[-1]
        hi, lo = max(d[-21:-1]), min(d[-21:-1])
        hi10, lo10 = max(d[-11:-1]), min(d[-11:-1])
        if x > hi:
            return 1
        if x < lo:
            return -1
        if pos_dir > 0 and x < lo10:
            return 0
        if pos_dir < 0 and x > hi10:
            return 0
        return None
    raise ValueError(strategy)


STOPS = {"dip1h": (0.02, 0.02)}  # (stop, target) as a share of entry price


def new_state() -> dict:
    return {"pos": None, "trades": []}


def _close(state, t, px, why, cost):
    p = state["pos"]
    gross = p["notional"] * p["dir"] * (px / p["entry"] - 1)
    pnl = gross - cost * p["notional"] * 2 - p["funding"]
    pnl = max(pnl, -p["margin"])
    state["trades"].append({"dir": p["dir"], "in": p["t"], "out": t, "entry": round(p["entry"], 2), "exit": round(px, 2),
                            "lev": p["lev"], "funding": round(p["funding"], 4), "pnlUsd": round(pnl, 4), "why": why})
    state["pos"] = None
    return pnl


def step(strategy: str, lev: float, state: dict, bar: dict, hcloses: list[float], dcloses: list[float], day_close: bool,
         funding_8h: float = DEFAULT_FUNDING_8H, cost: float = COST_SIDE, extra_funding_8h: float = 0.0,
         margin: float = MARGIN_USD) -> list[str]:
    """Process one closed hourly bar. bar = {t,o,h,l,c}. hcloses ends with bar['c']."""
    ev = []
    p = state["pos"]
    t = bar["t"]
    if p:
        p["age"] += 1
        p["funding"] += p["notional"] * (p["dir"] * funding_8h + extra_funding_8h) / 8
        adverse = bar["l"] if p["dir"] > 0 else bar["h"]
        if p["dir"] * (adverse / p["entry"] - 1) <= -(1 / lev - MAINT):
            liq_px = p["entry"] * (1 - p["dir"] * (1 / lev - MAINT))
            _close(state, t, liq_px, "liquidated", cost)
            state["trades"][-1]["pnlUsd"] = -p["margin"]
            return ["liquidated"]
        st = STOPS.get(strategy)
        if st:
            stop_px = p["entry"] * (1 - p["dir"] * st[0])
            tgt_px = p["entry"] * (1 + p["dir"] * st[1])
            if (p["dir"] > 0 and bar["l"] <= stop_px) or (p["dir"] < 0 and bar["h"] >= stop_px):
                fill = min(bar["o"], stop_px) if p["dir"] > 0 else max(bar["o"], stop_px)
                _close(state, t, fill, "stop", cost)
                return ["stop"]
            if (p["dir"] > 0 and bar["h"] >= tgt_px) or (p["dir"] < 0 and bar["l"] <= tgt_px):
                fill = max(bar["o"], tgt_px) if p["dir"] > 0 else min(bar["o"], tgt_px)
                _close(state, t, fill, "target", cost)
                return ["target"]
    pos_dir = state["pos"]["dir"] if state["pos"] else 0
    age = state["pos"]["age"] if state["pos"] else 0
    want = decide(strategy, pos_dir, hcloses, dcloses, day_close, age)
    if want is None or want == pos_dir:
        return ev
    if pos_dir:
        _close(state, t, bar["c"], "signal", cost)
        ev.append("exit")
    if want:
        state["pos"] = {"dir": want, "entry": bar["c"], "t": t, "lev": lev, "margin": margin,
                        "notional": margin * lev, "funding": 0.0, "age": 0}
        ev.append("long" if want > 0 else "short")
    return ev


def is_day_close(t: int) -> bool:
    """Hourly bar starting at t (unix seconds) is the last hour of its UTC day."""
    return (t + 3600) % 86400 == 0


def stats(pnls: list[float], seed: int = 7) -> dict:
    import random
    n = len(pnls)
    w = [x for x in pnls if x > 0]
    lo = [x for x in pnls if x <= 0]
    cum = peak = dd = 0.0
    for x in pnls:
        cum += x
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    lb = None
    if n >= 5:
        r = random.Random(seed)
        means = sorted(sum(r.choice(pnls) for _ in range(n)) / n for _ in range(1000))
        lb = round(means[49], 4)
    return {"trades": n, "wins": len(w), "winRatePct": round(100 * len(w) / n, 1) if n else None,
            "pnlUsd": round(sum(pnls), 2), "profitFactor": round(sum(w) / -sum(lo), 2) if lo and sum(lo) < 0 else None,
            "worstUsd": round(min(pnls), 2) if pnls else None, "maxDrawdownUsd": round(dd, 2),
            "avgTradeLow95Usd": lb}
