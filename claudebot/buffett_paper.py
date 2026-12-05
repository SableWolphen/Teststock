#!/usr/bin/env python3
"""Buffett-style PAPER desk (board request 2026-12-05). Free, runs after each US close.

Holds the current picks from docs/data/claudebot-buffett-research.json (rebuilt every Sunday):
  buffett10     the 10 cheapest stocks passing every Buffett rule
  buffett_safe  the 10 passers ranked best on cheapness + low beta ("Buffett's Alpha")
$25 pretend per stock, equal weight, marked at each daily close next to the same money in SPY bought the
same day. When the research's yearly rebalance changes a basket, its pretend value moves into the new
picks at that close (0.05% charged on the money moved). A stock with no price today keeps its last mark.
PAPER ONLY: no orders, no live rule changes, not eligible for automatic live promotion (a passing record
becomes a board proposal). Writes docs/data/claudebot-buffett-paper.json.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RES = os.path.join(ROOT, "docs", "data", "claudebot-buffett-research.json")
OUT = os.path.join(ROOT, "docs", "data", "claudebot-buffett-paper.json")
USD_PER_PICK, COST, BENCH = 25.0, 0.0005, "SPY"
NAMES = {"buffett10": "Buffett rules, 10 cheapest", "buffett_safe": "Buffett rules + low risk (cheap, safe, quality)"}


def load(p, d=None):
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return d


def update(led: dict, picks: dict, as_of: str, closes: dict) -> list[str]:
    """Pure bookkeeping (tested): open, re-mark or rebalance each basket. closes = {sym: (day, px)}."""
    ev = []
    for k, name in NAMES.items():
        syms = [s for s in (picks.get(k) or []) if s in closes]
        if not syms or BENCH not in closes:
            continue
        b = led["baskets"].get(k)
        day = closes[BENCH][0]

        def mark(bk):
            for s, h in bk["holdings"].items():
                if s in closes:
                    h["last"] = closes[s][1]
            bk["value"] = round(sum(h["usd"] * h["last"] / h["entry"] for h in bk["holdings"].values()), 4)
            bk["spyValue"] = round(bk["spyUsd"] * closes[BENCH][1] / bk["spyEntry"], 4)
            bk["markedOn"] = day

        if b is None:
            usd = USD_PER_PICK * len(syms)
            led["baskets"][k] = b = {"name": name, "startedOn": day, "asOf": as_of, "invested": usd,
                                     "holdings": {s: {"usd": USD_PER_PICK * (1 - COST), "entry": closes[s][1], "last": closes[s][1]} for s in syms},
                                     "spyUsd": usd, "spyEntry": closes[BENCH][1], "rebalances": []}
            ev.append(f"{name}: started with {', '.join(syms)}")
        elif b["asOf"] != as_of or set(b["holdings"]) != set(syms):
            mark(b)
            val = b["value"] * (1 - COST)
            b["rebalances"].append({"on": day, "from": sorted(b["holdings"]), "to": syms, "valueUsd": round(val, 2)})
            b["holdings"] = {s: {"usd": val / len(syms), "entry": closes[s][1], "last": closes[s][1]} for s in syms}
            b["asOf"] = as_of
            ev.append(f"{name}: rebalanced into {', '.join(syms)}")
        mark(b)
        b["pnlUsd"] = round(b["value"] - b["invested"], 2)
        b["spyPnlUsd"] = round(b["spyValue"] - b["invested"], 2)
        b["vsSpyUsd"] = round(b["pnlUsd"] - b["spyPnlUsd"], 2)
        worst = min(b["holdings"].items(), key=lambda kv: kv[1]["last"] / kv[1]["entry"])
        b["worst"] = {"symbol": worst[0], "pct": round(100 * (worst[1]["last"] / worst[1]["entry"] - 1), 1)}
    return ev


def main():
    res = load(RES)
    cur = (res or {}).get("currentPicks")
    if not cur:
        print("no research picks yet; nothing to do")
        return
    led = load(OUT) or {"schemaVersion": 1, "mode": "paper", "liveEligible": False,
                        "note": ("PAPER ONLY Buffett-style desk: $25 pretend per pick, daily closes, vs the same money in SPY. Picks come from "
                                 "claudebot-buffett-research.json and change once a year (end of June). Never places orders."),
                        "baskets": {}, "runs": []}
    syms = sorted({s for k in NAMES for s in (cur["picks"].get(k) or [])} | {BENCH})
    sys.path.insert(0, HERE)
    from copycat_paper import latest_closes  # noqa: E402
    closes = latest_closes(syms)
    ev = update(led, cur["picks"], cur["asOf"], closes)
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    led["updatedAt"] = now
    led["leaderboard"] = sorted(({"id": k, "name": b["name"], "pnlUsd": b["pnlUsd"], "spyPnlUsd": b["spyPnlUsd"], "vsSpyUsd": b["vsSpyUsd"],
                                  "invested": b["invested"], "since": b["startedOn"], "worst": b["worst"]} for k, b in led["baskets"].items()),
                                key=lambda r: -r["vsSpyUsd"])
    led["runs"] = (led.get("runs") or [])[-99:] + [{"t": now, "events": ev}]
    with open(OUT, "w") as f:
        json.dump(led, f, indent=1)
    print("\n".join(ev) or "marked")


if __name__ == "__main__":
    main()
