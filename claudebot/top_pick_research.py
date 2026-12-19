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


def collect(syms, start, end, cfg):
    """All signals, by session, plus SPY daily closes. Batch-by-batch and month-by-month to keep memory small."""
    d0 = (date.fromisoformat(start) - timedelta(days=12)).isoformat()
    closes = {}                                 # sym -> {day: close}
    for i in range(0, len(syms), 50):
        for s, bs in bars(syms[i:i + 50], "1Day", d0, end).items():
            closes[s] = {b["t"][:10]: b["c"] for b in bs}
    days = sorted(d for d in closes.get("SPY", {}) if start <= d <= end)
    prev_day = {d: p for p, d in zip([None] + days, days)}
    sigs = defaultdict(list)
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
                                                "reason": t["reason"]})
            print(f"{a}..{b}: {sum(len(sigs[d]) for d in sigs if a <= d <= b)} signals", flush=True)
    return days, sigs, closes.get("SPY", {}), have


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


def main():
    end = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    syms = tp.universe()
    cfg = dtp.settings()
    t0 = time.time()
    days, sigs, spy, have = collect(syms, START, end, cfg)
    pol, picks, stats = replay(days, sigs)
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
        "mostPicked": sorted(({"pair": k, "picks": v["n"], "avgPct": round(v["retSum"] / v["n"], 3)} for k, v in picked.items()), key=lambda r: -r["picks"])[:12],
        "recentPicks": picks[-25:],
        "limitations": [
            "Today's liquid stocks were chosen for the list, so names that collapsed or delisted before now are missing (survivorship bias makes results look better, not worse).",
            "IEX bars are a slice of all trading; quiet names may miss bars, and real fills can be worse than the next bar's open.",
            "Costs are 0.03% per side; small accounts with fractional shares often pay more in spread.",
            "Backtests alone never promote a desk: forward paper or real fills are required (AGENTS.md).",
        ],
        "runtimeSec": round(time.time() - t0),
    }
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1); f.write("\n")
    print(json.dumps({k: out[k] for k in ("verdict", "verdictText", "period", "universe")}, indent=1))
    for k in ("every", "ranked", "top3", "top1", "top1live"):
        r = res[k]
        print(f"{k:7s} trades {r['trades']:6d}  PF {r['profitFactor']}  avg {r['avgTradePct']}%  $100->{r['hundredDollarEnd']}  boot {r['bootstrapLowPct']}")
    print("spy hold $100->", spy_end)
    return 0


if __name__ == "__main__":
    sys.exit(main())
