#!/usr/bin/env python3
"""Copycat PAPER desk (board 2026-12-02: "Paper trader them all"). Free, runs in GitHub Actions after the close.

Paper-follows the Autopilot leaderboard portfolios listed in claudebot/copycat_holdings.json: $25 pretend in each,
split by its listed weights, marked at each daily close, next to $25 pretend in SPY bought the same day.
- A portfolio starts on the first run where it has holdings; until then it is "waiting for holdings".
- When its holdings change in the file, its current pretend value is moved into the new mix at that close
  (a small cost is charged on the money moved).
- If any of its symbols has no price today, it is skipped this run (never guessed).
PAPER ONLY: no orders, no live rule changes. After-close marks, not executable fills.
Writes docs/data/claudebot-copycat-paper.json.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HOLD = os.path.join(HERE, "copycat_holdings.json")
OUT = os.path.join(ROOT, "docs", "data", "claudebot-copycat-paper.json")
USD, COST, BENCH = 25.0, 0.0005, "SPY"


def load(p, d=None):
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return d


def latest_closes(syms):
    """{symbol: (day, close)} for each symbol's most recent completed daily bar (Alpaca, split-adjusted)."""
    h = {"APCA-API-KEY-ID": os.environ["ALPACA_API_KEY"], "APCA-API-SECRET-KEY": os.environ["ALPACA_API_SECRET"], "User-Agent": "teststock"}
    start = (datetime.now(timezone.utc) - timedelta(days=10)).date().isoformat(); out = {}
    syms = sorted(syms)
    for i in range(0, len(syms), 50):
        tok = None
        while True:
            url = (f"https://data.alpaca.markets/v2/stocks/bars?symbols={','.join(syms[i:i + 50])}&timeframe=1Day&start={start}"
                   f"&adjustment=split&feed=iex&limit=10000" + (f"&page_token={tok}" if tok else ""))
            d = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=40).read())
            for s, bars in (d.get("bars") or {}).items():
                for b in bars:
                    out[s] = (b["t"][:10], float(b["c"]))
            tok = d.get("next_page_token")
            if not tok:
                break
    return out


def norm(holdings):
    w = {}
    for x in holdings or []:
        s = str(x.get("symbol", "")).upper().strip(); v = float(x.get("weight", 0) or 0)
        if s and v > 0:
            w[s] = w.get(s, 0) + v
    t = sum(w.values())
    return {s: v / t for s, v in sorted(w.items())} if t > 0 else {}


def step(led, cfg, px, now_iso):
    """Advance the ledger one run. px = {symbol: (day, close)}. Pure (no network) so it can be tested."""
    books = led.setdefault("portfolios", {})
    bench = px.get(BENCH)
    for p in cfg.get("portfolios", []):
        pid = p["id"]; w = norm(p.get("holdings"))
        b = books.setdefault(pid, {"name": p["name"], "pilot": p.get("pilot"), "status": "waiting for holdings", "history": []})
        b["name"], b["pilot"], b["leaderboardWhenAdded"] = p["name"], p.get("pilot"), p.get("leaderboard")
        if not w:
            if not b.get("shares"):
                b["status"] = "waiting for holdings"
            continue
        missing = [s for s in w if s not in px]
        if missing or not bench:
            b["status"] = "no price today for " + ", ".join(missing or [BENCH]) + " (skipped this run)"
            continue
        day = max(px[s][0] for s in w)
        if any(px[s][0] != day for s in w) or bench[0] != day:
            b["status"] = "prices not from the same day (skipped this run)"
            continue
        ver = hashlib.sha1(json.dumps(w, sort_keys=True).encode()).hexdigest()[:10]
        if not b.get("shares"):                                    # start
            b.update({"startDay": day, "startValue": USD, "benchShares": USD / bench[1], "version": ver,
                      "shares": {s: USD * f * (1 - COST) / px[s][1] for s, f in w.items()}, "changes": []})
        elif b.get("version") != ver:                              # holdings changed: move value into the new mix
            val = sum(q * px[s][1] for s, q in b["shares"].items() if s in px)
            if any(s not in px for s in b["shares"]):
                b["status"] = "no price for an old holding (rebalance waits)"
                continue
            old = {s: q * px[s][1] / val for s, q in b["shares"].items()} if val else {}
            moved = sum(abs(w.get(s, 0) - old.get(s, 0)) for s in set(w) | set(old)) / 2
            val *= 1 - COST * moved
            b["shares"] = {s: val * f / px[s][1] for s, f in w.items()}
            b["version"] = ver; b.setdefault("changes", []).append({"day": day, "movedPct": round(100 * moved, 1)})
        val = sum(q * px[s][1] for s, q in b["shares"].items())
        bv = b["benchShares"] * bench[1]
        mark = {"day": day, "value": round(val, 4), "spyValue": round(bv, 4)}
        if b["history"] and b["history"][-1]["day"] == day:
            b["history"][-1] = mark
        else:
            b["history"].append(mark)
        b["history"] = b["history"][-400:]
        b["pctSinceStart"] = round(100 * (val / b["startValue"] - 1), 2)
        b["spyPctSinceStart"] = round(100 * (bv / USD - 1), 2)
        b["vsSpyPts"] = round(b["pctSinceStart"] - b["spyPctSinceStart"], 2)
        b["daysTracked"] = len(b["history"])
        b["weights"] = {s: round(f, 4) for s, f in w.items()}
        b["status"] = "tracking"
    for pid in list(books):                                        # dropped from the file: keep the record, mark it
        if pid not in {p["id"] for p in cfg.get("portfolios", [])}:
            books[pid]["status"] = "removed from the list"
    tracked = [dict(id=k, name=v["name"], pct=v["pctSinceStart"], vsSpy=v["vsSpyPts"], days=v["daysTracked"])
               for k, v in books.items() if v.get("status") == "tracking"]
    led["leaderboard"] = sorted(tracked, key=lambda r: -r["pct"])
    led["waiting"] = sorted(v["name"] for v in books.values() if v.get("status") == "waiting for holdings")
    led["generatedAt"] = now_iso
    return led


def main():
    cfg = load(HOLD, {}) or {}
    led = load(OUT) or {"schemaVersion": 1, "mode": "paper",
                        "note": "PAPER ONLY copycat desk: $25 pretend in each Autopilot leaderboard portfolio (holdings from "
                                "claudebot/copycat_holdings.json), marked at daily closes against $25 pretend in SPY. "
                                "Never places orders; going live needs the board's approval."}
    syms = {s for p in cfg.get("portfolios", []) for s in norm(p.get("holdings"))} | {BENCH}
    if not os.environ.get("ALPACA_API_KEY"):
        print("no Alpaca key; skipped"); return 0
    px = latest_closes(syms)
    step(led, cfg, px, datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"))
    with open(OUT, "w") as f:
        json.dump(led, f, indent=1)
    print(json.dumps({"tracking": led["leaderboard"], "waiting": len(led["waiting"])}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
