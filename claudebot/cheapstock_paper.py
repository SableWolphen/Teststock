#!/usr/bin/env python3
"""Cheap-STOCK call PAPER desk (board, 2026-11-11: "options on cheap stocks as well, not just the big
ones"). On real historical option prices (claudebot-cheapstock-calls-research.json) one version of the
idea made money in both the 2024 and the unseen 2025-26 period, also with a wide buy/sell gap: the
Dip signal on a stock priced $25 or less, buying the call that sits WITHIN 3% OF THE PRICE and costs
$50 or less, about 30 days out, sold by the stock rule. That evidence is thin (53 trades, nine names,
five trades made two-thirds of the profit), so it is tested here at live quotes before anything else.

Runs after each close in GitHub (free). NEVER places an order. One pretend contract per signal:
  entry  Dip signal at today's close (RSI(2) < 5 above the 200-day average) on any name in the bot's
         options scan list priced $25 or less -> the expiry nearest 30 days; the call closest to the
         price, within 3% of it, costing <= $50 at the ASK with fees. No such call: no trade.
  exit   the stock closes above its 5-day average, after 10 trading days, or 5% below entry -> sell at the BID
Known gap: earnings dates are not available here, so a position can sit through a report.
Writes docs/data/claudebot-cheapstock-paper.json. Real money would need the board's standing bar
(30+ paper trades over 20+ sessions, profit factor >= 1.3, a profit with doubled costs) and the governor.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "docs", "data", "claudebot-cheapstock-paper.json")
sp = importlib.util.spec_from_file_location("cheapcall_paper", os.path.join(HERE, "cheapcall_paper.py"))
cc = importlib.util.module_from_spec(sp); sp.loader.exec_module(cc)
dp = cc.dp
CAP, MAX_PX, NEAR = 50.0, 25.0, 0.03
NAME = "Cheap stock calls (stock $25 or less, call within 3% of the price for $50 or less, sold on the bounce)"


def pick(sym, px, today, cap=CAP, ok=None):
    """The call within 3% of the price, nearest 30 days, costing <= cap at the ask. ok(bid, ask) -> bool, if
    given, drops quotes first (the live-rule mirror uses it for the live desk's quote filters)."""
    best, tok = None, None
    for _ in range(4):
        url = (f"https://data.alpaca.markets/v1beta1/options/snapshots/{sym}?feed=indicative&type=call&limit=1000"
               f"&expiration_date_gte={today + timedelta(days=24)}&expiration_date_lte={today + timedelta(days=37)}"
               f"&strike_price_gte={px * (1 - NEAR):.2f}&strike_price_lte={px * (1 + NEAR):.2f}" + (f"&page_token={tok}" if tok else ""))
        d = dp.get(url)
        for occ, sn in (d.get("snapshots") or {}).items():
            q = sn.get("latestQuote") or {}; a, b = float(q.get("ap") or 0), float(q.get("bp") or 0)
            mo = dp.OCC.match(occ)
            if not mo or a <= 0 or b <= 0 or a * 100 + dp.FEE > cap or (ok and not ok(b, a)):
                continue
            k = int(mo.group(4)) / 1000; exp = datetime.strptime(mo.group(2), "%y%m%d").date()
            if abs(k / px - 1) > NEAR:
                continue
            key = (abs((exp - today).days - 30), abs(k - px), k)
            if best is None or key < best[0]:
                best = (key, {"symbol": occ, "strike": k, "expiration": exp.isoformat(), "ask": a, "bid": b,
                              "otmPct": round(100 * (k / px - 1), 1), "spreadPct": round(100 * (a - b) / ((a + b) / 2), 1)})
        tok = d.get("next_page_token")
        if not tok:
            break
    return best[1] if best else None


def board(row, st):
    t, o = st["trades"], list(st["open"].values())
    hi = lambda x: x.get("etfPx", 0) >= 10
    lq = live_quote_ok(load_cfg())
    lv = lambda x: x.get("bid") is not None and lq(float(x["bid"]), float(x["ask"]))
    return [row("cheapstock", st["name"], t, len(o)),
            row("cheapstock_10to25", "of which stocks priced $10 to $25", [x for x in t if hi(x)], sum(1 for x in o if hi(x))),
            row("cheapstock_under10", "of which stocks under $10", [x for x in t if not hi(x)], sum(1 for x in o if not hi(x))),
            row("cheapstock_livequote", "of which the live desk's quote filters would also have bought", [x for x in t if lv(x)], sum(1 for x in o if lv(x)))]


# ---- Live-rule mirror (CEO 2026-11-29) -------------------------------------------------------------------
# The desk above buys any call near the price, however wide its quote: its first 7 trades had buy/sell gaps of
# 18-136% of the mid, and the LIVE desk (optbuy_bot.py) would have skipped every one (it needs <= 15% and a
# positive forecast after the gap). So its record says little about the live rule. This mirror applies the
# live desk's own settings, read from optbuy_config.json so it stays in step: the quote filters at entry, then
# the live exits: a resting +10% take-profit, a -30% premium stop at the bid, and the stock rule.
# Not mirrored (no data here): the P/E and analyst-rating filter, the earnings skip, the Gatekeeper check,
# the live budget (this keeps the $50 paper cap). Paper only; it never places an order.
LIVE_KEY = "cheapstock_live"
LIVE_NAME = "Live-rule mirror: only quotes the live desk would buy, live exits (+10% take-profit, -30% premium stop, stock rule)"


def load_cfg():
    try:
        return json.load(open(os.path.join(HERE, "optbuy_config.json")))
    except Exception:  # noqa: BLE001
        return {}


def _forecast(rc, bid, ask):
    """Same formula as optbuy_bot.forecast (kept in step by test_cheapstock_paper.py)."""
    mid = (bid + ask) / 2; g = rc.get("assumedGap") or {}
    assumed = max(float(g.get("abs", 0.01)), mid * float(g.get("pctOfPrice", 0)) / 100)
    return round(ask * 100 * rc["expectedRetPct"] / 100 - max(0.0, (ask - bid) - assumed) * 100, 2)


def live_quote_ok(cfg):
    rc = (cfg.get("rules") or {}).get("cheapStock") or {}
    cap = float((cfg.get("contract") or {}).get("maxSpreadPctOfMid", 15))
    def ok(bid, ask):
        if bid <= 0 or ask < bid or not rc.get("expectedRetPct"):
            return False
        mid = (bid + ask) / 2
        return ask - bid <= mid * cap / 100 + 1e-9 and _forecast(rc, bid, ask) > 0
    return ok


def quote(sym):
    q = dp.get(f"https://data.alpaca.markets/v1beta1/options/snapshots?symbols={sym}&feed=indicative").get("snapshots") or {}
    lq = (q.get(sym) or {}).get("latestQuote") or {}
    return float(lq.get("bp") or 0), float(lq.get("ap") or 0)


def step_live(led, bars_by_sym, today, universe, cfg, quoter=None):
    """One evening of the live-rule mirror. Uses its own lastDay so it can run after the main desk."""
    quoter = quoter or quote
    st = led["strategies"].setdefault(LIVE_KEY, {"name": LIVE_NAME, "open": {}, "trades": [], "lastDay": None})
    st["name"] = LIVE_NAME
    x = cfg.get("exit") or {}
    stop, n, max_hold, at_dte = float(x.get("stockStopPct", 5)), int(x.get("bounceSma", 5)), int(x.get("maxHoldDays", 10)), int(x.get("exitAtDte", 5))
    tpp, psp = x.get("takeProfitPct"), x.get("premiumStopPct")
    ok = live_quote_ok(cfg); made = []; nofit = full = 0; last = None
    for s in universe:
        bars = bars_by_sym.get(s) or []
        d = [a for a, _ in bars]; c = [b for _, b in bars]
        if len(c) < 210 or (st.get("lastDay") and d[-1] <= st["lastDay"]):
            continue
        day = d[-1]; last = max(last or "", day); pos = st["open"].get(s)
        if pos:
            if day <= pos["in"]:
                continue                                   # as live: no exit on the day it was bought
            bid, _ = quoter(pos["symbol"]); cost = pos["ask"]
            held = sum(1 for z in d if pos["in"] < z <= day)
            dte = (datetime.strptime(pos["expiration"], "%Y-%m-%d").date() - datetime.strptime(day, "%Y-%m-%d").date()).days
            tgt = max(math.ceil(round(cost * (1 + tpp / 100) * 100, 6)) / 100, round(cost + 0.02, 2)) if tpp else None
            why, px = None, bid
            if tgt is not None and bid >= tgt:
                why, px = "take-profit", tgt              # the resting order fills at its limit once the bid reaches it
            elif c[-1] <= pos["etfPx"] * (1 - stop / 100):
                why = "stock stop"
            elif dte <= at_dte:
                why = "expiry near"
            elif c[-1] > sum(c[-n:]) / n:
                why = "bounce"
            elif held >= max_hold:
                why = "time"
            elif psp and 0 < bid <= cost * (1 - psp / 100):
                why = f"premium stop (-{psp:g}%)"
            if why and px <= 0 and why != "take-profit":
                made.append(f"mirror: {pos['symbol']} wanted to sell ({why}) but the bid is 0; retries next evening")
                continue
            if why:
                pnl = round((px - cost) * 100 - 2 * dp.FEE, 2)
                st["trades"].append({**pos, "out": day, "exitBid": px, "why": why, "pnlUsd": pnl, "retPct": round(100 * (px / cost - 1), 1),
                                     "etfRetPct": round(100 * (c[-1] / pos["etfPx"] - 1), 2), "days": held})
                del st["open"][s]; made.append(f"mirror sold {pos['symbol']} {why} {pnl:+.2f}")
        elif c[-1] <= MAX_PX and c[-1] > sum(c[-200:]) / 200 and dp.rsi2(c[-31:]) < 5:
            if st["open"]:                                 # live holds one option at a time
                full += 1
                continue
            opt = pick(s, c[-1], today, ok=ok)
            if opt:
                st["open"][s] = {**opt, "in": day, "etfPx": c[-1], "underlying": s}; made.append(f"mirror bought {opt['symbol']} at {opt['ask']}")
            else:
                nofit += 1
    if last:
        st["lastDay"] = last
    if nofit:
        made.append(f"mirror: {nofit} signal{'s' if nofit > 1 else ''} had no quote the live desk would buy")
    if full:
        made.append(f"mirror: {full} signal{'s' if full > 1 else ''} skipped (one option at a time)")
    rows = [r for r in led.get("leaderboard") or [] if r.get("id") != LIVE_KEY]
    t = st["trades"]; w = [z["pnlUsd"] for z in t if z["pnlUsd"] > 0]; l = [z["pnlUsd"] for z in t if z["pnlUsd"] <= 0]
    rows.append({"id": LIVE_KEY, "name": LIVE_NAME, "trades": len(t), "wins": len(w), "winRatePct": round(100 * len(w) / len(t), 1) if t else None,
                 "pnlUsd": round(sum(w + l), 2), "avgRetPct": round(sum(z["retPct"] for z in t) / len(t), 1) if t else None,
                 "profitFactor": round(sum(w) / -sum(l), 2) if l and sum(l) < 0 else None, "open": len(st["open"])})
    led["leaderboard"] = rows
    if made and led.get("runs"):
        led["runs"][-1]["detail"] = ", ".join([led["runs"][-1]["detail"]] + made)
    return led


def new_ledger():
    return {"schemaVersion": 1, "mode": "paper", "lastDay": None,
            "note": "PAPER ONLY. Dip signal on stocks priced $25 or less; the call within 3% of the price costing $50 or less; sold by the stock rule. Earnings dates are not skipped.",
            "strategies": {"cheapstock": {"name": NAME, "open": {}, "trades": []}}, "runs": []}


def step(led, bars, today, universe, cfg=None, quoter=None):
    led = cc.step(led, bars, today, key="cheapstock", syms=universe, picker=pick, max_px=MAX_PX, board=board)
    return step_live(led, bars, today, universe, cfg if cfg is not None else load_cfg(), quoter)


def main():
    dp.H = {"APCA-API-KEY-ID": os.environ["ALPACA_API_KEY"], "APCA-API-SECRET-KEY": os.environ["ALPACA_API_SECRET"], "User-Agent": "teststock"}
    sp2 = importlib.util.spec_from_file_location("ob", os.path.join(HERE, "options_backtest.py")); ob = importlib.util.module_from_spec(sp2); sp2.loader.exec_module(ob)
    universe = list(json.load(open(os.path.join(HERE, "optbuy_config.json")))["scanUniverse"])
    try:   # board 2026-11-11 "watch all stocks": also every optionable stock the nightly scan found in the cheap range
        scan = json.load(open(os.path.join(os.path.dirname(HERE), "docs", "data", "claudebot-optbuy-scan.json")))
        universe += [x for x in scan.get("discovered") or [] if x not in universe]
        rows = scan.get("symbols") or {}
        universe = [x for x in universe if (rows.get(x) or {}).get("lastClose", 0) <= MAX_PX * 1.06 or x not in rows]
    except Exception as e:  # noqa: BLE001
        print("scan file unavailable, fixed list only:", e, file=sys.stderr)
    try:
        led = json.load(open(OUT))
    except Exception:  # noqa: BLE001
        led = new_ledger()
    today = datetime.now(timezone.utc).date(); bars = {}
    for s in universe:
        try:
            bars[s] = ob.daily_bars(s, (today - timedelta(days=600)).isoformat())[0]
        except Exception as e:  # noqa: BLE001
            print("no bars", s, str(e)[:60], file=sys.stderr)
    led = step(led, bars, today, universe)
    json.dump(led, open(OUT, "w"), indent=1)
    print(led["runs"][-1]["detail"])


if __name__ == "__main__":
    main()
