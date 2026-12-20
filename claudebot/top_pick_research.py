#!/usr/bin/env python3
"""Top-pick research (RESEARCH ONLY): would "scan ~400 markets, trade only the top one" have made money?

Board 2026-12-19 sent the "Opus trading system" TikTok ($200 -> $4,000 in 48 hours, 416 markets, only the top
one, 24/7, every trade it can find) with "Do this". This replays it on real history so the board gets numbers
instead of a clip. On every session since 2025-01, for every stock/ETF in top_pick.universe() (~400), it runs
the market-wide lab's day-trade strategies (daytrade_paper.settings(): parameters chosen on 2023-24 data, so
2025+ is unseen) on Alpaca 5-minute bars, then compares, walk-forward (a rank only uses earlier sessions):

  every    every signal on every stock: "keep the system on 24/7 taking every trade it can find"
  ranked   every signal, but only from pairs whose earlier record qualifies for the top list
  top3     up to 3 trades a session from the top-10 list (first to fire)
  top1     ONE trade a session: the first signal from the top-10 list ("only trades the top one")
  top1live the same, but only strategies the HOURLY executor can trade as simulated (top_pick.LIVE_STRATEGIES)
  spyHold  just holding SPY over the same sessions
  tick_*   the same, also charging half a 1-cent spread per side (what cheap stocks really cost)
  hb_*     traded the way ClaudeBot can: bought at an hourly run, exits held by Robinhood as an OCO
  hbtick_* both

Each trade is in and out the same day (flat by 15:40 ET), fills at the next bar's open, 0.03%/side costs
(the "double cost" columns use 0.06%/side). "$100 test" = $100 compounding: top1 puts the whole $100 in its
one trade; every/ranked/top3 split it equally over that session's trades.

Writes docs/data/claudebot-top-pick-research.json. Places no orders and touches no account data.
Data: Alpaca (IEX feed), ALPACA_API_KEY / ALPACA_API_SECRET.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "docs", "data", "claudebot-top-pick-research.json")
sys.path.insert(0, HERE)
import top_pick as tp  # noqa: E402

_s = importlib.util.spec_from_file_location("dtp", os.path.join(HERE, "daytrade_paper.py"))
dtp = importlib.util.module_from_spec(_s); _s.loader.exec_module(dtp)
dtb = dtp.dtb

START = "2025-01-02"
WARMUP = 40            # sessions used only to build the first rankings
POSITION_USD = 25.0


def alpaca(path, tries=6):
    key, sec = os.environ["ALPACA_API_KEY"], os.environ["ALPACA_API_SECRET"]
    for i in range(tries):
        req = urllib.request.Request("https://data.alpaca.markets" + path,
                                     headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec, "User-Agent": "teststock"})
        try:
            return json.loads(urllib.request.urlopen(req, timeout=90).read())
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and i < tries - 1:
                time.sleep(5 * (i + 1)); continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if i < tries - 1:
                time.sleep(5 * (i + 1)); continue
            raise


def bars(syms, timeframe, start, end):
    out = defaultdict(list)
    tok = None
    while True:
        q = (f"/v2/stocks/bars?symbols={','.join(syms)}&timeframe={timeframe}&start={start}&end={end}"
             f"&adjustment=split&feed=iex&limit=10000" + (f"&page_token={tok}" if tok else ""))
        d = alpaca(q)
        for s, bs in (d.get("bars") or {}).items():
            out[s].extend(bs)
        tok = d.get("next_page_token")
        if not tok:
            return out


def months(a, b):
    d = date.fromisoformat(a).replace(day=1)
    end = date.fromisoformat(b)
    while d <= end:
        nxt = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
        yield max(d, date.fromisoformat(a)).isoformat(), min(nxt - timedelta(days=1), end).isoformat()
        d = nxt


def conv(b):
    return {"t": datetime.fromisoformat(b["t"].replace("Z", "+00:00")), "o": float(b["o"]), "h": float(b["h"]),
            "l": float(b["l"]), "c": float(b["c"]), "v": float(b.get("v") or 0)}


# ClaudeBot's hourly runs (EXECUTOR.md, Chicago 8:44 9:44 10:14 11:14 12:14 1:14 2:14 2:44) as the ET 5-minute bar
# each one trades into. The 2:44 CT run (15:45 ET bar) sells anything still open.
RUNS = [(9, 45), (10, 45), (11, 15), (12, 15), (13, 15), (14, 15), (15, 15)]
LAST_RUN = (15, 45)
OCO_MIN_GAP = 0.0025     # Robinhood OCO legs must sit >= 0.25% from the market
FAR_TP = 0.15            # OCO needs a take-profit leg; strategies without a target get a far one
KNOWN_AT_OPEN = ("gap", "gaplive")   # their trigger is the opening price, known by the first run


def _m(x):
    return x[0] * 60 + x[1]


def tick_cost(px):
    """Half a 1-cent spread on each side, as a fraction: 0.33% round trip on a $3 stock, 0.02% on a $50 one."""
    return 2 * 0.005 / px if px and px > 0 else 0.0


def bracket(st, p, bars, pc, sig):
    """The same signal traded the way ClaudeBot can: bought at the first hourly run that could see it, exits held
    by Robinhood as an OCO (stop-market + take-profit limit) at the strategy's own levels re-anchored to the price
    actually paid, anything left sold at the 2:44 CT run. None if an OCO can't be placed or nothing is left to gain."""
    bars = [b for b in bars if 9 * 60 + 30 <= dtb.hm(b) < 16 * 60]
    if len(bars) < 20:
        return None
    known = 9 * 60 + 35 if st in KNOWN_AT_OPEN else dtb.hm({"t": datetime.fromisoformat(sig["entryT"].replace("Z", "+00:00"))})
    run = next((r for r in RUNS if _m(r) - 5 >= known), None)          # the run must see the closed trigger bar
    if run is None:
        return None
    ei = next((i for i, b in enumerate(bars) if dtb.hm(b) >= _m(run)), None)
    if ei is None or dtb.hm(bars[ei]) >= _m(LAST_RUN):
        return None
    px = bars[ei]["o"]
    if st == "orb":
        n = p["mins"] // 5
        stop = min(b["l"] for b in bars[:n])
        target = px + p["r"] * (px - stop) if p.get("r") else None
    elif st in ("gap", "gaplive"):
        stop, target = px * (1 - p["stop"] / 100), pc
    elif st == "vwap":
        pv = vol = 0.0
        for b in bars[:ei]:
            w = max(b["v"], 1.0); pv += (b["h"] + b["l"] + b["c"]) / 3 * w; vol += w
        stop, target = px * (1 - p["k"] / 100), (pv / vol if vol else None)
    elif st == "mom":
        stop, target = px * (1 - 0.005), None
    else:
        return None
    if stop >= px or (target is not None and target <= px * (1 + OCO_MIN_GAP)):
        return None
    stop = min(stop, px * (1 - OCO_MIN_GAP))
    target = target if target is not None else px * (1 + FAR_TP)
    out, reason = None, "time"
    for j in range(ei, len(bars)):
        b = bars[j]
        if dtb.hm(b) >= _m(LAST_RUN):
            out = b["o"]; break
        if b["l"] <= stop:
            out, reason = min(stop, b["o"]), "stop"; break
        if j > ei and b["h"] >= target:
            out, reason = max(target, b["o"]), "target"; break
    if out is None:
        out = bars[-1]["c"]
    return {"entryT": bars[ei]["t"].astimezone(timezone.utc).isoformat().replace("+00:00", "Z"), "entry": px,
            "ret": out / px * (1 - dtb.COST) / (1 + dtb.COST) - 1, "reason": reason}


def collect(syms, start, end, cfg):
    """All signals, by session, plus SPY daily closes. Batch-by-batch and month-by-month to keep memory small."""
    d0 = (date.fromisoformat(start) - timedelta(days=12)).isoformat()
    closes = {}                                 # sym -> {day: close}
    for i in range(0, len(syms), 50):
        for s, bs in bars(syms[i:i + 50], "1Day", d0, end).items():
            closes[s] = {b["t"][:10]: b["c"] for b in bs}
    days = sorted(d for d in closes.get("SPY", {}) if start <= d <= end)
    prev_day = {d: p for p, d in zip([None] + days, days)}
    sigs, hsig = defaultdict(list), defaultdict(list)     # 5-minute signals, and the same traded hourly with OCO exits
    have = set()
    batches = [syms[i:i + 50] for i in range(0, len(syms), 50)]
    with ThreadPoolExecutor(max_workers=4) as pool:        # 4 requests in flight keeps well under Alpaca's 200/min
        for a, b in months(start, end):
            for raw in pool.map(lambda bt: bars(bt, "5Min", f"{a}T13:00:00Z", f"{b}T21:00:00Z"), batches):
                for s, bs in raw.items():
                    byday = defaultdict(list)
                    for x in bs:
                        bb = conv(x)
                        byday[bb["t"].astimezone(dtb.ET).date().isoformat()].append(bb)
                    for d, dbars in byday.items():
                        if d not in prev_day:
                            continue
                        pd = prev_day[d] or max((k for k in closes.get(s, {}) if k < d), default=None)
                        pc = closes.get(s, {}).get(pd) if pd else None
                        if not pc:
                            continue
                        have.add(s)
                        dbars.sort(key=lambda z: z["t"])
                        for st, c in cfg.items():
                            t = dtb.simulate(st, c["params"], dbars, pc)
                            if t:
                                sigs[d].append({"day": d, "strategy": st, "symbol": s, "entryT": t["entryT"], "ret": t["ret"],
                                                "reason": t["reason"], "entry": t["entry"]})
                                h = bracket(st, c["params"], dbars, pc, t)
                                if h:
                                    hsig[d].append({"day": d, "strategy": st, "symbol": s, **h})
            print(f"{a}..{b}: {sum(len(sigs[d]) for d in sigs if a <= d <= b)} signals", flush=True)
    return days, sigs, closes.get("SPY", {}), have, hsig


def with_tick_cost(sigs):
    return {d: [dict(x, ret=x["ret"] - tick_cost(x.get("entry"))) for x in v] for d, v in sigs.items()}


def replay(days, sigs):
    """Walk-forward: before each session, rank pairs on the previous LOOKBACK sessions only."""
    stats, hist = {}, []
    pol = {k: [] for k in ("every", "ranked", "top3", "top1", "top1live")}   # [(day, [rets])]
    picks = []
    for i, d in enumerate(days):
        if i > tp.LOOKBACK:                                            # drop the session leaving the window
            for s in sigs.get(days[i - tp.LOOKBACK - 1], []):
                tp.add(stats, f"{s['strategy']}|{s['symbol']}", 100 * s["ret"], POSITION_USD, sign=-1)
        today = sigs.get(d, [])
        if i >= WARMUP:
            ranked = tp.rank(stats)
            ok = {p for p, _ in ranked}
            pol["every"].append((d, [s["ret"] for s in today]))
            pol["ranked"].append((d, [s["ret"] for s in today if f"{s['strategy']}|{s['symbol']}" in ok]))
            pol["top3"].append((d, [s["ret"] for s in tp.pick(today, ranked, n=3)]))
            p1 = tp.pick(today, ranked, n=1)
            pol["top1"].append((d, [s["ret"] for s in p1]))
            live_ranked = [(p, sc) for p, sc in ranked if p.split("|", 1)[0] in tp.LIVE_STRATEGIES]
            pl = tp.pick([s for s in today if s["strategy"] in tp.LIVE_STRATEGIES], live_ranked, n=1)
            pol["top1live"].append((d, [s["ret"] for s in pl]))
            if p1:
                picks.append({"day": d, "strategy": p1[0]["strategy"], "name": dtb.NAMES[p1[0]["strategy"]], "symbol": p1[0]["symbol"],
                              "entryT": p1[0]["entryT"], "rank": p1[0]["rank"], "retPct": round(100 * p1[0]["ret"], 3), "reason": p1[0]["reason"]})
        for s in today:                                                # the session is over: it may rank tomorrow
            tp.add(stats, f"{s['strategy']}|{s['symbol']}", 100 * s["ret"], POSITION_USD)
    return pol, picks, stats


def describe(rows):
    rets = [r for _, rs in rows for r in rs]
    s = tp.summarize(rets, sessions=sum(1 for _, rs in rows if rs), position_usd=POSITION_USD)
    v = 100.0
    for _, rs in rows:
        if rs:
            v *= 1 + sum(rs) / len(rs)
    s["hundredDollarEnd"] = round(v, 2)
    s["tradesPerSession"] = round(len(rets) / len(rows), 1) if rows else 0
    mon = defaultdict(float)
    for d, rs in rows:
        mon[d[:7]] += POSITION_USD * sum(rs)
    s["monthlyPnlUsd"] = {k: round(v, 2) for k, v in sorted(mon.items())}
    s["monthsUp"] = sum(v > 0 for v in mon.values()); s["months"] = len(mon)
    return s


def list_is_current(now, path=OUT):
    """CEO 2026-12-20: True when the published liveTopList already covers the last finished session.
    This workflow had ONE evening slot, and GitHub starts this repo's evening slots hours late (07:00-12:30 UTC
    the next morning the week of 2026-12-07) or drops them; fast_paper.py trades the list at 13:20 UTC. Backup
    slots run with --if-stale and skip the ~30-minute replay when an earlier run already covered the session."""
    import mktcal
    try:
        with open(path) as f:
            asof = (json.load(f).get("liveTopList") or {}).get("asOf")
    except (OSError, ValueError):
        asof = None
    want = mktcal.last_finished_session(now)
    return bool(asof) and asof >= want, asof, want


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    now = datetime.now(timezone.utc)
    if "--if-stale" in argv:
        ok, asof, want = list_is_current(now)
        if ok:
            print(json.dumps({"status": "skip", "detail": f"top list from {asof} already covers {want}"}))
            return 0
        print(f"top list from {asof or 'nowhere'} is behind {want}: replaying")
    # the last session whose close (+30 min for late bars) has passed; same rule --if-stale checks against
    import mktcal
    end = mktcal.last_finished_session(now)
    syms = tp.universe()
    cfg = dtp.settings()
    t0 = time.time()
    days, sigs, spy, have, hsig = collect(syms, START, end, cfg)
    pol, picks, stats = replay(days, sigs)
    # board 2026-12-19 follow-up: the same rankings, (a) charging a realistic penny spread, (b) traded the way ClaudeBot
    # can (hourly run + Robinhood OCO exits), (c) both. Each world ranks on its own results, walk-forward.
    for tag, ss in (("tick", with_tick_cost(sigs)), ("hb", hsig), ("hbtick", with_tick_cost(hsig))):
        pp, pk, st_ = replay(days, ss)
        for k in ("every", "top3", "top1"):
            pol[f"{tag}_{k}"] = pp[k]
        if tag == "tick":                              # the full-speed paper trader (fast_paper.py) trades this list
            tick_picks, tick_stats = pk, st_
            if len(days) > tp.LOOKBACK:                # the next session's window: drop the session that leaves it
                for x in ss.get(days[-tp.LOOKBACK - 1], []):
                    tp.add(tick_stats, f"{x['strategy']}|{x['symbol']}", 100 * x["ret"], POSITION_USD, sign=-1)
    ev = days[WARMUP:]
    half = len(ev) // 2
    res = {}
    keep = ("trades", "profitFactor", "avgTradePct", "pnlUsd", "hundredDollarEnd")
    for k, rows in pol.items():
        r = describe(rows)
        h1, h2 = describe(rows[:half]), describe(rows[half:])
        r["halves"] = [{"from": rows[0][0], "to": rows[half - 1][0], **{x: h1[x] for x in keep}},
                       {"from": rows[half][0], "to": rows[-1][0], **{x: h2[x] for x in keep}}]
        res[k] = r
    t1 = res["top1"]
    bys = defaultdict(list)
    for p in picks:
        bys[p["strategy"]].append(p["retPct"] / 100)
    t1["byStrategy"] = {k: {"name": dtb.NAMES[k], "hourlyTradable": k in tp.LIVE_STRATEGIES,
                            **{x: tp.summarize(v)[x] for x in ("trades", "winRatePct", "avgTradePct", "profitFactor")}}
                        for k, v in sorted(bys.items(), key=lambda kv: -len(kv[1]))}
    t1["needsFiveMinutePct"] = round(100 * sum(p["strategy"] not in tp.LIVE_STRATEGIES for p in picks) / len(picks), 1) if picks else None
    rets1 = [r for _, rs in pol["top1"] for r in rs]
    stress = []
    for extra in (0.05, 0.10, 0.20):                     # extra % per side on top of the 0.03% already charged
        rr = [r - 2 * extra / 100 for r in rets1]
        v = 100.0
        for r in rr:
            v *= 1 + r
        g = sum(x for x in rr if x > 0); l = -sum(x for x in rr if x <= 0)
        stress.append({"extraPerSidePct": extra, "avgTradePct": round(100 * sum(rr) / len(rr), 3) if rr else None,
                       "profitFactor": round(g / l, 2) if l else None, "hundredDollarEnd": round(v, 2)})
    t1["costStress"] = stress
    t1["breakEvenExtraCostPerSidePct"] = round((t1["avgTradePct"] or 0) / 2, 3)
    s0 = spy.get(days[WARMUP - 1]) if len(days) >= WARMUP else None
    spy_end = round(100 * spy[days[-1]] / s0, 2) if s0 else None
    res["spyHold"] = {"hundredDollarEnd": spy_end, "returnPct": round(spy_end - 100, 2) if spy_end else None}
    g = tp.gates(res["top1"])
    beats_spy = spy_end is not None and res["top1"]["hundredDollarEnd"] > spy_end
    beats_every = (res["top1"]["avgTradePct"] or -9) > (res["every"]["avgTradePct"] or -9)
    picked = defaultdict(lambda: {"n": 0, "retSum": 0.0})
    for p in picks:
        a = picked[f"{p['name']} on {p['symbol']}"]; a["n"] += 1; a["retSum"] += p["retPct"]
    e, lv = res["every"], res["top1live"]
    caveat = (f" But: the newer half is weaker (PF {t1['halves'][1]['profitFactor']}); the edge is gone if real spreads cost about "
              f"{t1['breakEvenExtraCostPerSidePct']:.2f}% more a side, which volatile stocks at the open often do; and "
              f"{t1['needsFiveMinutePct']}% of picks need 5-minute monitoring the hourly executor can't do. The hourly-tradable version: "
              f"$100 -> ${lv['hundredDollarEnd']:.2f} (PF {lv['profitFactor']}, {lv['trades']} trades).")
    if g["passed"] and beats_spy:
        verdict, text = "PROMISING ON PAPER", (f"Top-pick passed the board gates on unseen 2025-26 history and beat holding SPY "
                                               f"(${t1['hundredDollarEnd']:.2f} vs ${spy_end:.2f} from $100); taking every trade lost "
                                               f"(${e['hundredDollarEnd']:.2f}).{caveat} History alone can't go live: the forward paper desk has to "
                                               f"prove it first.")
    elif (t1["profitFactor"] or 0) >= 1.0 and (t1["pnlUsdDoubleCost"] or 0) > 0:
        verdict, text = "MIXED", (f"Top-pick made a little (${t1['hundredDollarEnd']:.2f} from $100, PF {t1['profitFactor']}) but "
                                  f"{'did not beat' if not beats_spy else 'only just beat'} holding SPY (${spy_end:.2f}) and missed "
                                  f"{', '.join(k for k, v in g['checks'].items() if not v) or 'no'} gate(s). Paper desk only.")
    else:
        how = "lost money" if t1["hundredDollarEnd"] < 100 else "had no real edge"
        dbl = " and loses once costs double" if (t1["pnlUsdDoubleCost"] or 0) <= 0 < (t1["pnlUsd"] or 0) else ""
        verdict, text = "NAY", (f"Top-pick {how} on unseen 2025-26 data: $100 -> ${t1['hundredDollarEnd']:.2f} "
                                f"(PF {t1['profitFactor']}{dbl}), vs ${spy_end:.2f} just holding SPY. Taking every trade: "
                                f"${e['hundredDollarEnd']:.2f}. Paper desk only, nothing goes live.")
    hb = res["hbtick_top1"]
    hg = tp.gates(hb)
    hb_beats = spy_end is not None and hb["hundredDollarEnd"] > spy_end
    bracket_text = (f"Traded the way ClaudeBot can (bought at an hourly run, exits held by Robinhood as an OCO) and charged a "
                    f"penny spread: $100 -> ${hb['hundredDollarEnd']:.2f} (PF {hb['profitFactor']}, {hb['trades']} trades; newer half PF "
                    f"{hb['halves'][1]['profitFactor']}), vs ${spy_end:.2f} holding SPY. "
                    + ("Passes the board gates on history: worth a forward paper desk." if hg["passed"] and hb_beats else
                       f"Misses {', '.join(k for k, v in hg['checks'].items() if not v) or 'SPY'}: not good enough for real money."))
    out = {
        "schemaVersion": 1, "mode": "research", "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "question": "TikTok 'Opus trading system' (board 2026-12-19): scan every market, trade only the top one, run 24/7. Would it have made money?",
        "period": {"start": days[0], "end": days[-1], "sessions": len(days), "warmupSessions": WARMUP, "evalStart": ev[0], "evalSessions": len(ev)},
        "universe": {"requested": len(syms), "withData": len(have)},
        "settings": {"topK": tp.TOP_K, "minPriorTrades": tp.MIN_N, "minPriorProfitFactor": tp.MIN_PF, "shrink": tp.SHRINK,
                     "lookbackSessions": tp.LOOKBACK, "costPerSidePct": dtb.COST * 100, "positionUsd": POSITION_USD,
                     "strategies": {k: {"name": dtb.NAMES[k], "params": v["params"], "source": v["source"]} for k, v in cfg.items()}},
        "policies": res, "top1Gates": g, "top1BeatsSpy": beats_spy, "top1BeatsEvery": beats_every,
        "verdict": verdict, "verdictText": text,
        "bracket": {"passed": hg["passed"] and hb_beats, "gates": hg["checks"], "beatsSpy": hb_beats, "text": bracket_text,
                    "runsEt": [f"{h}:{m:02d}" for h, m in RUNS], "lastRunEt": f"{LAST_RUN[0]}:{LAST_RUN[1]:02d}",
                    "ocoMinGapPct": OCO_MIN_GAP * 100, "farTakeProfitPct": FAR_TP * 100,
                    "tickCost": "half of a 1-cent spread per side ($0.005/price)"},
        "mostPicked": sorted(({"pair": k, "picks": v["n"], "avgPct": round(v["retSum"] / v["n"], 3)} for k, v in picked.items()), key=lambda r: -r["picks"])[:12],
        "recentPicks": picks[-25:],
        "tickPicks": tick_picks[-40:],
        "liveTopList": {
            "asOf": days[-1], "forSessionAfter": days[-1], "world": "tick (penny-spread costs)",
            "note": "Ranked on the last LOOKBACK sessions up to and including asOf; fast_paper.py trades the first signal from it on the next session.",
            "pairs": [{"pair": k, "strategy": k.split("|")[0], "symbol": k.split("|")[1], "name": f"{dtb.NAMES[k.split('|')[0]]} on {k.split('|')[1]}",
                       "score": round(sc, 4), "trades": tick_stats[k]["trades"], "avgPct": round(tick_stats[k]["retSum"] / tick_stats[k]["trades"], 3)}
                      for k, sc in tp.rank(tick_stats)[:tp.TOP_K]],
            "params": {k: v["params"] for k, v in cfg.items()}},
        "limitations": [
            "Today's liquid stocks were chosen for the list, so names that collapsed or delisted before now are missing (survivorship bias makes results look better, not worse).",
            "IEX bars are a slice of all trading; quiet names may miss bars, and real fills can be worse than the next bar's open.",
            "Costs are 0.03% per side; the tick_ and hbtick_ policies also charge half a 1-cent spread per side ($0.005/price).",
            "hb_ policies: a Robinhood OCO needs whole shares, so a small account can only use them on stocks it can afford a share of.",
            "Backtests alone never promote a desk: forward paper or real fills are required (AGENTS.md).",
        ],
        "runtimeSec": round(time.time() - t0),
    }
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1); f.write("\n")
    print(json.dumps({k: out[k] for k in ("verdict", "verdictText", "period", "universe")}, indent=1))
    for k in ("every", "ranked", "top3", "top1", "top1live", "tick_every", "tick_top1", "hb_every", "hb_top1", "hbtick_every", "hbtick_top3", "hbtick_top1"):
        r = res[k]
        print(f"{k:7s} trades {r['trades']:6d}  PF {r['profitFactor']}  avg {r['avgTradePct']}%  $100->{r['hundredDollarEnd']}  boot {r['bootstrapLowPct']}")
    print("spy hold $100->", spy_end)
    print(bracket_text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
