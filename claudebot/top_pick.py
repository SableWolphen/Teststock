#!/usr/bin/env python3
"""ClaudeBot Top-pick (PAPER / RESEARCH ONLY): scan every market, trade only the best-ranked setup.

Board 2026-12-19 sent a TikTok ("Opus checks all 416 markets ... it only trades the top one ... then it keeps
the system on 24/7 taking every trade it can possibly find") with "Do this". The market-wide lab already
replays the "every trade it can find" half of that pitch on every watched stock, and it loses after costs.
This module is the other half: before each session, rank every strategy+stock pair on its OWN EARLIER record
only (walk-forward, no peeking at the day being traded), then take just the first signal of the day that
comes from one of the top-ranked pairs.

Shared by top_pick_research.py (history), daytrade_wide.py (the forward paper desk) and radar_build.py.
It never places orders and never adds a ticker to a live desk; anything live goes through promote.py's
gates like every other paper desk.
"""
from __future__ import annotations

import json
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))

TOP_K = 10        # the "top list": best-ranked pairs going into a session
MIN_N = 5         # a pair needs at least this many earlier trades to be ranked
MIN_PF = 1.3      # ... and at least this profit factor on them
SHRINK = 10       # score = avg return x n / (n + SHRINK): a pair with few trades can't top the list on luck alone
LOOKBACK = 60     # research: sessions of history a rank uses

# Strategies the HOURLY executor can trade the way they are simulated. The others need 5-minute entries, stops and
# targets (EXECUTOR.md: one run an hour; stops for fractional shares are only checked at those runs).
LIVE_STRATEGIES = ("gaplive",)

# Board gates for real money (CEO.md standing order 2026-11-06). Paper results only; promote.py decides.
GATES = {"minTrades": 30, "minSessions": 20, "minProfitFactor": 1.3}


def universe():
    """Every stock/ETF the wide scan watches: Dip desk funds, options desk lists, then the wide extras."""
    ob = json.load(open(os.path.join(HERE, "optbuy_config.json")))
    dc = json.load(open(os.path.join(HERE, "dip_config.json")))
    try:
        extra = json.load(open(os.path.join(HERE, "wide_universe.json"))).get("extra", [])
    except (OSError, ValueError):
        extra = []
    seen, out = set(), []
    for s in dc["symbols"] + ob["symbols"] + ob.get("scanUniverse", []) + extra:
        if s not in seen:
            seen.add(s); out.append(s)
    return out


def pair_score(n, gain, loss, ret_sum):
    """Rank score from a pair's earlier trades, or None if it doesn't qualify for the top list."""
    if n < MIN_N:
        return None
    pf = gain / loss if loss > 0 else (float("inf") if gain > 0 else 0.0)
    if pf < MIN_PF:
        return None
    avg = ret_sum / n
    if avg <= 0:
        return None
    return avg * n / (n + SHRINK)


def rank(stats):
    """stats: {"strategy|SYMBOL": {"trades", "gain", "loss", "retSum"}} built from EARLIER sessions only.
    Returns [(pair, score)], best first."""
    out = []
    for k, a in stats.items():
        s = pair_score(a.get("trades", 0), a.get("gain", 0.0), a.get("loss", 0.0), a.get("retSum", 0.0))
        if s is not None:
            out.append((k, s))
    out.sort(key=lambda x: (-x[1], x[0]))
    return out


def pick(signals, ranked, k=TOP_K, n=1):
    """signals: one session's signals [{"strategy", "symbol", "entryT", ...}].
    Returns the first `n` (one per stock) by entry time that come from the top-k pairs; at the same entry
    time the higher-ranked pair wins. Nothing from outside the top list is ever taken."""
    top = {p: (i + 1, s) for i, (p, s) in enumerate(ranked[:k])}
    cand = [s for s in signals if f"{s['strategy']}|{s['symbol']}" in top]
    cand.sort(key=lambda s: (s["entryT"], top[f"{s['strategy']}|{s['symbol']}"][0]))
    out, seen = [], set()
    for s in cand:
        if s["symbol"] in seen:
            continue
        seen.add(s["symbol"])
        r, sc = top[f"{s['strategy']}|{s['symbol']}"]
        out.append(dict(s, rank=r, rankScore=round(sc, 4)))
        if len(out) >= n:
            break
    return out


def add(stats, pair, ret_pct, position_usd=25.0, sign=1):
    """Add (sign=1) or remove (sign=-1) one trade from a pair's running stats. ret_pct is in percent."""
    a = stats.setdefault(pair, {"trades": 0, "gain": 0.0, "loss": 0.0, "retSum": 0.0})
    pnl = position_usd * ret_pct / 100
    a["trades"] += sign
    a["retSum"] += sign * ret_pct
    if pnl > 0:
        a["gain"] += sign * pnl
    else:
        a["loss"] += sign * -pnl
    if a["trades"] <= 0:
        stats.pop(pair, None)


def summarize(rets, sessions=None, position_usd=25.0, extra_cost=0.0006, seed=7):
    """rets: trade returns as fractions. Stats a board member can read, plus the gate inputs."""
    n = len(rets)
    if not n:
        return {"trades": 0, "sessions": sessions or 0, "winRatePct": None, "avgTradePct": None, "profitFactor": None,
                "pnlUsd": 0.0, "pnlUsdDoubleCost": 0.0, "bootstrapLowPct": None}
    g = sum(r for r in rets if r > 0); l = -sum(r for r in rets if r <= 0)
    mean = sum(rets) / n
    if n > 3000:                     # thousands of trades: the normal approximation is as good and far faster
        sd = (sum((r - mean) ** 2 for r in rets) / (n - 1)) ** 0.5
        low = mean - 1.645 * sd / n ** 0.5
    else:
        rng = random.Random(seed)
        low = sorted(sum(rng.choice(rets) for _ in range(n)) / n for _ in range(1000))[50]
    return {"trades": n, "sessions": sessions if sessions is not None else n,
            "winRatePct": round(100 * sum(r > 0 for r in rets) / n, 1),
            "avgTradePct": round(100 * sum(rets) / n, 3),
            "profitFactor": round(g / l, 2) if l > 0 else None,
            "pnlUsd": round(position_usd * sum(rets), 2),
            "pnlUsdDoubleCost": round(position_usd * sum(r - extra_cost for r in rets), 2),
            "bootstrapLowPct": round(100 * low, 3)}


def gates(s):
    """Which board gates a summarize() result passes (paper evidence only; promote.py still decides)."""
    chk = {
        "trades": s["trades"] >= GATES["minTrades"],
        "sessions": (s.get("sessions") or 0) >= GATES["minSessions"],
        "profitFactor": (s.get("profitFactor") or 0) >= GATES["minProfitFactor"],
        "profitAtDoubleCost": (s.get("pnlUsdDoubleCost") or 0) > 0,
        "bootstrapAboveZero": (s.get("bootstrapLowPct") if s.get("bootstrapLowPct") is not None else -1) > 0,
    }
    return {"checks": chk, "passed": all(chk.values())}
