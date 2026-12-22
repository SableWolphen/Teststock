#!/usr/bin/env python3
"""Market Radar data (board 2026-12-19): one small file for docs/radar.html, the sphere of every market ClaudeBot scans.

Reads the market-wide lab (claudebot-daytrade-wide.json: today's move per stock, strategy+stock records, the
Top-pick paper desk), the Top-pick history test (claudebot-top-pick-research.json), the real-money scoreboard
(claudebot-scoreboard.json) and the hourly 24/7 crypto scan (claudebot-signal.json; the page also reads that one
live). Writes docs/data/claudebot-radar.json. Read-only: no orders, no account numbers or balances.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "docs", "data")
OUT = os.path.join(DATA, "claudebot-radar.json")
sys.path.insert(0, HERE)
import top_pick as tp  # noqa: E402


def load(name):
    try:
        with open(os.path.join(DATA, name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def build(wide, research, score, signal, universe, now=None, fast=None):
    now = now or datetime.now(timezone.utc)
    pairs = wide.get("pairs") or {}
    ranked = tp.rank(pairs)
    best = {}                                   # symbol -> (score, pair name)
    for k, s in ranked:
        sym = k.split("|", 1)[1]
        if sym not in best:
            best[sym] = (s, pairs[k]["name"])
    T = wide.get("topPick") or {}
    top_list = T.get("nextTopList") or [{"pair": k, "name": pairs[k]["name"], "score": round(s, 4)} for k, s in ranked[:tp.TOP_K]]
    for r in top_list:
        a = pairs.get(r["pair"]) or {}
        if a.get("trades"):
            r.update({"trades": a["trades"], "avgPct": round(a["retSum"] / a["trades"], 3),
                      "winRatePct": round(100 * a.get("wins", 0) / a["trades"], 1),
                      "profitFactor": round(a["gain"] / a["loss"], 2) if a.get("loss") else None})
    on_list = {}
    for i, r in enumerate(top_list):
        on_list.setdefault(r["pair"].split("|", 1)[1], i + 1)
    moves = (wide.get("today") or {}).get("moves") or {}
    for m in ((wide.get("today") or {}).get("topMovers") or []) + ((wide.get("today") or {}).get("bottomMovers") or []):
        moves.setdefault(m["symbol"], m["dayPct"])
    markets = []
    for sym in universe:
        e = best.get(sym)
        markets.append({"s": sym, "k": "stock", "m": moves.get(sym), "e": round(e[0], 4) if e else None,
                        "b": e[1] if e else None, "r": on_list.get(sym)})
    for c in signal.get("coins") or []:
        markets.append({"s": c["symbol"], "k": "crypto", "m": c.get("change24hPct"), "e": None, "b": None, "r": None,
                        "setup": bool(c.get("setup")), "trend": c.get("trend")})
    pol = research.get("policies") or {}
    hist = None
    if pol:
        hist = {"verdict": research.get("verdict"), "text": research.get("verdictText"), "period": research.get("period"),
                "universe": research.get("universe"),
                "hundred": {k: (pol.get(k) or {}).get("hundredDollarEnd") for k in ("top1", "top1live", "hbtick_top1", "top3", "every", "spyHold")},
                "bracket": research.get("bracket"),
                "costStress": (pol.get("top1") or {}).get("costStress"), "needsFiveMinutePct": (pol.get("top1") or {}).get("needsFiveMinutePct"),
                "halves": [{k: h.get(k) for k in ("from", "to", "profitFactor", "hundredDollarEnd")} for h in (pol.get("top1") or {}).get("halves") or []],
                "top1": {k: (pol.get("top1") or {}).get(k) for k in ("trades", "winRatePct", "profitFactor", "avgTradePct", "monthsUp", "months")},
                "every": {k: (pol.get("every") or {}).get(k) for k in ("trades", "winRatePct", "profitFactor", "avgTradePct", "tradesPerSession")},
                "gates": (research.get("top1Gates") or {}).get("checks"), "generatedAt": research.get("generatedAt")}
    v, curve = 100.0, [100.0]
    for t in T.get("trades") or []:                 # the video's "$100 test", done honestly on the paper desk
        v *= 1 + t["retPct"] / 100; curve.append(round(v, 2))
    lead = wide.get("leaderboard") or []
    every_lab = None
    if wide.get("strategies"):
        tr = sum(a["trades"] for a in wide["strategies"].values())
        pnl = sum(a["gain"] - a["loss"] for a in wide["strategies"].values())
        every_lab = {"trades": tr, "pnlUsd": round(pnl, 2), "sessions": len(wide.get("days") or []), "positionUsd": wide.get("positionUsd", 25)}
    tot = score.get("totals") or {}
    return {
        "schemaVersion": 1, "generatedAt": now.isoformat().replace("+00:00", "Z"),
        "note": "Read-only picture of what ClaudeBot scans. Stocks: the market-wide lab after each close. Crypto: the hourly 24/7 scan. "
                "Top pick = the paper desk's choice; nothing here is an order.",
        "counts": {"markets": len(markets), "stocks": len(universe), "crypto": sum(m["k"] == "crypto" for m in markets),
                   "ranked": len(ranked), "withMove": sum(m["m"] is not None for m in markets)},
        "session": (wide.get("today") or {}).get("date"), "labUpdatedAt": wide.get("updatedAt"), "cryptoAt": signal.get("generatedAt"),
        "markets": markets,
        "topList": top_list,
        "topPick": {"last": (T.get("today") or {}).get("pick"), "detail": (T.get("today") or {}).get("detail"),
                    "stats": T.get("stats"), "gates": (T.get("gates") or {}).get("checks"), "recent": (T.get("trades") or [])[-8:][::-1],
                    "hundred": round(v, 2), "curve": curve[-300:], "sessionsWatched": len(T.get("sessions") or [])},
        "everyTradeLab": every_lab, "labLeaderboard": [{k: r.get(k) for k in ("name", "trades", "winRatePct", "pnlUsd", "profitFactor")} for r in lead],
        "history": hist,
        "realMoney": {"botUsd": tot.get("bot"), "spyUsd": tot.get("spy"), "savingsUsd": tot.get("savings"), "verdict": score.get("verdict"),
                      "trades": len(score.get("trades") or []), "at": score.get("generatedAt")},
        "fastPaper": ({"stats": fast.get("stats"), "gates": (fast.get("gates") or {}).get("checks"), "hundred": fast.get("hundred"),
                       "curve": fast.get("curve"), "recent": (fast.get("trades") or [])[-6:][::-1], "openNow": fast.get("openNow"),
                       "sessions": len(fast.get("sessions") or {}), "lastSession": (sorted((fast.get("sessions") or {}).items()) or [[None, None]])[-1],
                       "updatedAt": fast.get("updatedAt")} if fast else None),
        "liveTopList": (research.get("liveTopList") or {}).get("pairs"), "liveTopListAsOf": (research.get("liveTopList") or {}).get("asOf"),
    }


def main():
    out = build(load("claudebot-daytrade-wide.json"), load("claudebot-top-pick-research.json"), load("claudebot-scoreboard.json"),
                load("claudebot-signal.json"), tp.universe(), fast=load("claudebot-fast-paper.json"))
    with open(OUT, "w") as f:
        json.dump(out, f, separators=(",", ":")); f.write("\n")
    print(json.dumps(out["counts"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
