#!/usr/bin/env python3
"""ClaudeBot market-wide paper lab (PAPER ONLY): replays today on every stock we watch.

After each close, pulls today's real 5-minute bars (Alpaca, IEX feed) for the whole universe
(Dip desk ETFs + options desk scanUniverse + wide_universe.json extras, ~400 names; board 2026-12-19) and runs the same four day-trade
strategies as the day-trade desk (daytrade_paper.py settings) on each one. Every signal is a $25
pretend trade. It also records how each stock did today (open->close and vs yesterday's close)
so the desk learns which strategies, stocks and kinds of days work.

Learning (no rule changes; suggestions only, the board approves anything live):
  - per strategy and per strategy+stock: trades, win rate, P&L, profit factor, over all days
  - `promising`: strategy+stock pairs with 20+ paper trades and profit factor >= 1.3
Places no orders and touches no account data. Writes docs/data/claudebot-daytrade-wide.json.

  python claudebot/daytrade_wide.py            # record every finished session not yet recorded (last 2 weeks)
  python claudebot/daytrade_wide.py 2026-11-02 # replay a past day
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "docs", "data", "claudebot-daytrade-wide.json")
_s = importlib.util.spec_from_file_location("dtp", os.path.join(HERE, "daytrade_paper.py"))
dtp = importlib.util.module_from_spec(_s); _s.loader.exec_module(dtp)
dtb = dtp.dtb
POSITION_USD = dtp.POSITION_USD
sys.path.insert(0, HERE)
import top_pick as tp  # noqa: E402
KEEP_TRADES_DAYS = 30          # detailed trades kept; aggregate stats keep everything


def universe():
    """Board 2026-12-19: the Dip desk funds, the options desk lists and the wide extras (~400 names, top_pick.universe())."""
    return tp.universe()


def alpaca(path):
    key, sec = os.environ["ALPACA_API_KEY"], os.environ["ALPACA_API_SECRET"]
    req = urllib.request.Request("https://data.alpaca.markets" + path,
                                 headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec, "User-Agent": "teststock"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def bars_multi(syms, timeframe, start, end):
    out = {}
    for i in range(0, len(syms), 50):
        tok = None
        while True:
            q = (f"/v2/stocks/bars?symbols={','.join(syms[i:i + 50])}&timeframe={timeframe}&start={start}&end={end}"
                 f"&adjustment=split&feed=iex&limit=10000" + (f"&page_token={tok}" if tok else ""))
            d = alpaca(q)
            for s, bs in (d.get("bars") or {}).items():
                out.setdefault(s, []).extend(bs)
            tok = d.get("next_page_token")
            if not tok:
                break
    return out


def fetch(day):
    syms = universe()
    d0 = date.fromisoformat(day)
    intraday = bars_multi(syms, "5Min", f"{day}T13:00:00Z", f"{day}T21:00:00Z")
    daily = bars_multi(syms, "1Day", (d0 - timedelta(days=10)).isoformat(), f"{day}T00:00:00Z")
    out = {"date": day, "symbols": {}}
    for s in syms:
        prev = [b for b in daily.get(s, []) if b["t"][:10] < day]
        if s in intraday and prev:
            out["symbols"][s] = {"prevClose": prev[-1]["c"], "bars": intraday[s]}
    return out


def stats(trades):
    return dtp.stats(trades)


def record(inp, led, now=None):
    now = now or datetime.now(timezone.utc)
    day = inp["date"]
    if day in led.get("days", []):
        return {"status": "skip", "detail": f"{day} already recorded"}
    syms = dtp.parse(inp)
    end = dtb.EXIT_HM[0] * 60 + dtb.EXIT_HM[1]
    complete = {s: v for s, v in syms.items() if v["bars"] and dtb.hm(v["bars"][-1]) >= end and v["prevClose"]}
    if len(complete) < 10:
        return {"status": "wait", "detail": f"only {len(complete)} stocks have a full day of bars"}
    cfg = dtp.settings()
    made, movers = [], []
    agg = led.setdefault("strategies", {})
    pairs = led.setdefault("pairs", {})
    ranked_before = tp.rank(pairs)                 # Top-pick desk: ranks use earlier sessions only
    for sym, v in complete.items():
        b = v["bars"]
        movers.append({"symbol": sym, "dayPct": round(100 * (b[-1]["c"] / v["prevClose"] - 1), 2),
                       "openToClosePct": round(100 * (b[-1]["c"] / b[0]["o"] - 1), 2)})
        for st, c in cfg.items():
            t = dtb.simulate(st, c["params"], b, v["prevClose"])
            if not t:
                continue
            rec = {"day": day, "strategy": st, "symbol": sym, "entryT": t["entryT"], "entry": t["entry"], "exit": t["exit"],
                   "retPct": round(100 * t["ret"], 3), "pnlUsd": round(POSITION_USD * t["ret"], 3), "reason": t["reason"]}
            made.append(rec)
            for key, store, name in ((st, agg, dtb.NAMES[st]), (f"{st}|{sym}", pairs, f"{dtb.NAMES[st]} on {sym}")):
                a = store.setdefault(key, {"name": name, "trades": 0, "wins": 0, "gain": 0.0, "loss": 0.0, "retSum": 0.0})
                a["trades"] += 1; a["wins"] += rec["pnlUsd"] > 0; a["retSum"] += rec["retPct"]
                if rec["pnlUsd"] > 0:
                    a["gain"] += rec["pnlUsd"]
                else:
                    a["loss"] += -rec["pnlUsd"]
    def view(a):
        return {"name": a["name"], "trades": a["trades"], "winRatePct": round(100 * a["wins"] / a["trades"], 1) if a["trades"] else None,
                "pnlUsd": round(a["gain"] - a["loss"], 2), "avgPct": round(a["retSum"] / a["trades"], 3) if a["trades"] else None,
                "profitFactor": round(a["gain"] / a["loss"], 2) if a["loss"] > 0 else None}
    movers.sort(key=lambda m: -m["dayPct"])
    today = {"date": day, "stocks": len(complete), "trades": len(made), "byStrategy": {}, "best": sorted(made, key=lambda t: -t["retPct"])[:10],
             "worst": sorted(made, key=lambda t: t["retPct"])[:5], "topMovers": movers[:10], "bottomMovers": movers[-5:][::-1],
             "breadthUpPct": round(100 * sum(m["dayPct"] > 0 for m in movers) / len(movers), 1)}
    for st in cfg:
        today["byStrategy"][st] = {"name": dtb.NAMES[st], **stats([t for t in made if t["strategy"] == st])}
    today["moves"] = {m["symbol"]: m["dayPct"] for m in movers}
    led["today"] = today
    top_pick_day(led, made, day, ranked_before)
    led["history"] = ([h for h in led.get("history", []) if h["date"] != day] + [{k: today[k] for k in ("date", "stocks", "trades", "breadthUpPct")} |
                      {"pnlUsd": round(sum(t["pnlUsd"] for t in made), 2), "byStrategy": {k: v["pnlUsd"] for k, v in today["byStrategy"].items()}}])[-400:]
    led["leaderboard"] = sorted((view(a) | {"id": k} for k, a in agg.items()), key=lambda r: -(r["pnlUsd"] or 0))
    pv = [view(a) | {"id": k} for k, a in pairs.items()]
    led["promising"] = sorted([p for p in pv if p["trades"] >= 20 and (p["profitFactor"] or 0) >= 1.3], key=lambda r: -(r["profitFactor"] or 0))[:15]
    led["bestPairs"] = sorted([p for p in pv if p["trades"] >= 3], key=lambda r: -(r["pnlUsd"] or 0))[:15]
    led["recentTrades"] = ([t for t in led.get("recentTrades", []) if t["day"] >= (date.fromisoformat(day) - timedelta(days=KEEP_TRADES_DAYS)).isoformat()] + made)[-3000:]
    led["days"] = (led.get("days", []) + [day])[-400:]
    led["topPick"]["nextTopList"] = next_top_list(led)
    led["updatedAt"] = now.isoformat().replace("+00:00", "Z")
    best = today["best"][0] if made else None
    detail = (f"{day}: {len(complete)} stocks, {len(made)} paper trades, {usd(sum(t['pnlUsd'] for t in made))}"
              + (f"; best {dtb.NAMES[best['strategy']]} on {best['symbol']} {best['retPct']:+.2f}%" if best else "")
              + f"; top mover {movers[0]['symbol']} {movers[0]['dayPct']:+.2f}%")
    led.setdefault("runs", []).append({"t": led["updatedAt"], "action": "paper-day", "detail": detail}); led["runs"] = led["runs"][-60:]
    return {"status": "ok", "detail": detail}


def top_pick_day(led, made, day, ranked_before):
    """Board 2026-12-19 Top-pick paper desk: one $25 pretend trade a session, the first signal from the
    top-10 strategy+stock pairs ranked on the lab's EARLIER sessions (top_pick.py). PAPER ONLY."""
    T = led.setdefault("topPick", {"note": "PAPER ONLY. Scan every market, take only the first signal of the session from the "
                                           "10 best-ranked strategy+stock pairs (ranked on earlier sessions only). Board 2026-12-19.",
                                   "sessions": [], "trades": []})
    if day in T["sessions"]:
        return None
    p = tp.pick(made, ranked_before, n=1)
    T["sessions"] = (T["sessions"] + [day])[-400:]
    T["topListUsed"] = [{"pair": k, "name": pairs_name(led, k), "score": round(s, 4)} for k, s in ranked_before[:tp.TOP_K]]
    if p:
        x = p[0]
        T["trades"].append({"day": day, "strategy": x["strategy"], "name": dtb.NAMES[x["strategy"]], "symbol": x["symbol"], "entryT": x["entryT"],
                            "rank": x["rank"], "retPct": x["retPct"], "pnlUsd": x["pnlUsd"], "reason": x["reason"]})
        T["trades"] = T["trades"][-400:]
    T["today"] = {"day": day, "pick": T["trades"][-1] if p else None,
                  "detail": (f"{day}: {T['trades'][-1]['name']} on {T['trades'][-1]['symbol']} {T['trades'][-1]['retPct']:+.2f}%" if p else
                             f"{day}: no signal from the top list" if ranked_before else f"{day}: no pair has enough history to rank yet")}
    rets = [t["retPct"] / 100 for t in T["trades"]]
    T["stats"] = tp.summarize(rets, sessions=len({t["day"] for t in T["trades"]}), position_usd=POSITION_USD)
    T["stats"]["sessionsWatched"] = len(T["sessions"])
    T["gates"] = tp.gates(T["stats"])
    # the version the hourly executor could really trade (top_pick.LIVE_STRATEGIES)
    L = T.setdefault("hourly", {"note": "Same desk, only strategies the hourly executor can trade as simulated.", "trades": []})
    live_ranked = [(k, s) for k, s in ranked_before if k.split("|", 1)[0] in tp.LIVE_STRATEGIES]
    pl = tp.pick([m for m in made if m["strategy"] in tp.LIVE_STRATEGIES], live_ranked, n=1)
    if pl:
        x = pl[0]
        L["trades"] = (L["trades"] + [{"day": day, "strategy": x["strategy"], "symbol": x["symbol"], "entryT": x["entryT"], "rank": x["rank"],
                                       "retPct": x["retPct"], "pnlUsd": x["pnlUsd"], "reason": x["reason"]}])[-400:]
    L["stats"] = tp.summarize([t["retPct"] / 100 for t in L["trades"]], sessions=len({t["day"] for t in L["trades"]}), position_usd=POSITION_USD)
    L["gates"] = tp.gates(L["stats"])
    return T["today"]


def pairs_name(led, k):
    a = (led.get("pairs") or {}).get(k)
    if a:
        return a["name"]
    st, sym = k.split("|", 1)
    return f"{dtb.NAMES.get(st, st)} on {sym}"


def next_top_list(led):
    """What goes into the NEXT session: ranked on everything recorded so far."""
    return [{"pair": k, "name": pairs_name(led, k), "score": round(s, 4)} for k, s in tp.rank(led.get("pairs") or {})[:tp.TOP_K]]


def usd(v):
    return ("-$" if v < 0 else "+$") + f"{abs(v):.2f}"


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    led = dtp.load(OUT) or {"schemaVersion": 1, "mode": "paper",
                            "note": "PAPER ONLY market-wide lab: the day-trade strategies replayed on every watched stock with $25 pretend trades. Never trades real money.",
                            "positionUsd": POSITION_USD, "days": [], "strategies": {}, "pairs": {}, "runs": []}
    now = datetime.now(timezone.utc)
    if argv:
        days = [argv[0]]
        if date.fromisoformat(argv[0]).weekday() >= 5:
            print(json.dumps({"status": "skip", "detail": "weekend"})); return 0
    else:
        days = pending_days(led, now)
        if not days:
            print(json.dumps({"status": "skip", "detail": "no finished session left to record"})); return 0
    outs, wrote = [], False
    for day in days:
        try:
            out = record(fetch(day), led, now)
        except Exception as e:  # noqa: BLE001 - one bad day must not lose the days already replayed in this run
            if len(days) == 1:
                raise
            out = {"status": "error", "detail": f"{day}: {type(e).__name__}: {e}"[:300]}
        outs.append(out); wrote = wrote or out["status"] == "ok"
    if wrote:
        with open(OUT, "w") as f:
            json.dump(led, f, indent=1); f.write("\n")
    print(json.dumps(outs[0] if len(outs) == 1 else outs, indent=1))
    return 0


def pending_days(led, now, lookback_days=14, max_days=5):
    """CEO 2026-12-13: finished sessions not yet recorded, oldest first.

    GitHub starts this workflow's 21:25 UTC slot many hours late (07:00-12:30 UTC the next morning all week
    of 2026-12-07). The old default, "today" by UTC date, then pointed at a session that had not opened yet,
    so every run found no full day of bars and exited cleanly: the lab recorded nothing after 2026-12-04
    while every run showed green. Now it replays each trading day in the last two weeks whose close (plus 15
    minutes for late bars) has passed and that is not in `days` yet, up to `max_days` per run."""
    sys.path.insert(0, HERE)
    import mktcal
    loc = now.astimezone(mktcal.CT)
    done, out = set(led.get("days") or []), []
    for back in range(lookback_days, -1, -1):
        d = loc.date() - timedelta(days=back)
        if not mktcal.is_trading_day(d) or d.isoformat() in done:
            continue
        if back == 0 and loc.hour * 60 + loc.minute < mktcal.close_minute(d) + 15:
            continue                                   # today's session is not finished yet
        out.append(d.isoformat())
    return out[:max_days]


if __name__ == "__main__":
    sys.exit(main())
