#!/usr/bin/env python3
"""LEAPS and cash-secured puts, PAPER (board, 2026-12-22: "do leaps, CSP and spreads").

Runs on GitHub inside the market loop, next to the put credit spread desk (spread_paper_gh.py).
NEVER places an order. Rules live in claudebot/leaps_csp_config.json; they are common starting rules, not
tested ones. This desk is the test.

  leaps  buy one long-dated call (12 to 26 months out, delta near 0.75) on a fund above its 200-day
         average. Sell at +50%, at -35%, or when under 180 days are left.
  csp    sell one put (25 to 45 days out, delta at most 0.25) on a fund above its 200-day average, with
         the full strike x 100 set aside in cash. Buy it back at half the credit, at 3x the credit, or
         with 7 days or less left.

Fills are the worse side of the quote (buy at the ask, sell at the bid) plus fees. One position per fund
per strategy. A failed quote never closes or opens anything.
Writes docs/data/claudebot-leaps-csp-paper.json, including the smallest cash one trade needed, so the
site can say honestly whether the account could have made it.
"""
from __future__ import annotations

import json
import math
import os
import re
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import mktcal

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "docs", "data", "claudebot-leaps-csp-paper.json")
CONFIG = os.path.join(HERE, "leaps_csp_config.json")
CT = ZoneInfo("America/Chicago")
OCC = re.compile(r"^([A-Z]+)(\d{6})([CP])(\d{8})$")
RATE = 0.04
H = None


def get(url):
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=30).read())


def ncdf(x):
    return 0.5 * (1 + math.erf(x / 2 ** 0.5))


def bs(S, K, T, iv, kind):
    """(price, delta) of a European option; close enough to choose a strike."""
    sd = iv * math.sqrt(T); d1 = (math.log(S / K) + (RATE + iv * iv / 2) * T) / sd; disc = K * math.exp(-RATE * T)
    call = S * ncdf(d1) - disc * ncdf(d1 - sd)
    return (call, ncdf(d1)) if kind == "C" else (call - S + disc, ncdf(d1) - 1)


def delta_of(sn, S, K, days, kind):
    """The feed's delta, or one implied from the mid price when the feed leaves it out (common on LEAPS)."""
    d = (sn.get("greeks") or {}).get("delta")
    if d not in (None, 0):
        return float(d)
    b, a = quote(sn); mid, T = (a + b) / 2, max(days, 0.5) / 365
    lo, hi = 0.03, 3.0
    if mid <= bs(S, K, T, lo, kind)[0] or mid >= bs(S, K, T, hi, kind)[0]:
        return None                                       # no volatility explains this price: a bad quote
    for _ in range(50):
        iv = (lo + hi) / 2
        lo, hi = (iv, hi) if bs(S, K, T, iv, kind)[0] < mid else (lo, iv)
    return bs(S, K, T, iv, kind)[1]


def quote(sn):
    q = (sn or {}).get("latestQuote") or {}
    return float(q.get("bp") or 0), float(q.get("ap") or 0)


def chain(sym, kind, lo, hi, k_lo, k_hi):
    url = (f"https://data.alpaca.markets/v1beta1/options/snapshots/{sym}?feed=indicative&type={'call' if kind == 'C' else 'put'}&limit=1000"
           f"&expiration_date_gte={lo}&expiration_date_lte={hi}&strike_price_gte={k_lo:.2f}&strike_price_lte={k_hi:.2f}")
    out, tok = {}, None
    for _ in range(8):
        d = get(url + (f"&page_token={tok}" if tok else ""))
        out.update(d.get("snapshots") or {}); tok = d.get("next_page_token")
        if not tok:
            break
    return out


def pick(snaps, sid, c, S, today):
    """The contract the rule wants, or (None, why)."""
    kind, rows, wide = ("C" if sid == "leaps" else "P"), [], 0
    for occ, sn in snaps.items():
        mo = OCC.match(occ)
        if not mo or mo.group(3) != kind:
            continue
        K = int(mo.group(4)) / 1000; exp = datetime.strptime(mo.group(2), "%y%m%d").date(); days = (exp - today).days
        bid, ask = quote(sn)
        if not c["minDte"] <= days <= c["maxDte"] or bid <= 0 or ask < bid:
            continue
        d = delta_of(sn, S, K, days, kind)
        if d is None:
            continue
        off = abs(days - c["targetDte"])
        if sid == "leaps":
            if not c["minDelta"] <= d <= c["maxDelta"]:
                continue
            key = (off, abs(d - c["targetDelta"]))
        else:
            if abs(d) > c["maxDelta"] or bid / K * 100 < c["minCreditPctOfStrike"]:
                continue
            key = (off, -abs(d))
        if ask - bid > max(c["maxSpreadUsd"], (ask + bid) / 2 * c["maxSpreadPctOfMid"] / 100) + 1e-9:
            wide += 1; continue
        rows.append((key, {"symbol": occ, "strike": K, "expiration": exp.isoformat(), "bid": bid, "ask": ask, "delta": round(d, 2)}))
    if not rows:
        return None, "quotes too wide" if wide else "no contract fits the rule"
    return min(rows, key=lambda r: r[0])[1], None


def exit_reason(sid, c, p, bid, ask, today):
    dte = (date.fromisoformat(p["expiration"]) - today).days
    if sid == "leaps":
        r = 100 * (bid / p["price"] - 1)
        return "profit target" if r >= c["takeProfitPct"] else "stop" if r <= -c["stopPct"] else "too little time left" if dte < c["exitAtDte"] else None
    return ("profit target" if ask <= p["price"] * (1 - c["takeProfitPctOfCredit"] / 100) else
            "stop" if ask >= p["price"] * c["stopAtMultipleOfCredit"] else "expiry near" if dte <= c["exitAtDte"] else None)


def pnl(sid, p, bid, ask, fee):
    per = bid - p["price"] if sid == "leaps" else p["price"] - ask
    return round(per * 100 - 2 * fee, 2)


def new_ledger(cfg):
    return {"schemaVersion": 1, "mode": "paper", "note": "PAPER ONLY. LEAPS and cash-secured puts at live quotes, filled at the worse side. New, untested rules.",
            "strategies": {s: {"name": cfg["strategies"][s]["name"], "open": {}, "trades": []} for s in ("leaps", "csp")}, "leaderboard": [], "runs": []}


def step(led, cfg, now, stock, quotes, get_chain):
    """One pass. stock = {fund: (price, [daily closes])}, quotes(list of symbols) -> snapshots,
    get_chain(fund, kind, from, to, strike lo, strike hi) -> snapshots."""
    loc = now.astimezone(CT); today = loc.date(); day = today.isoformat(); nowz = now.isoformat().replace("+00:00", "Z")
    hm = loc.strftime("%H:%M"); ev = []; fee = cfg["feePerContract"]
    held = sorted({p["symbol"] for st in led["strategies"].values() for p in st["open"].values()})
    snaps = quotes(held) if held else {}
    for sid, st in led["strategies"].items():
        c = cfg["strategies"][sid]
        for und, p in list(st["open"].items()):
            bid, ask = quote(snaps.get(p["symbol"]))
            if ask <= 0 or ask < bid or (sid == "leaps" and bid <= 0):
                continue                                  # no usable quote: keep the position, try again next pass
            p.update(lastBid=bid, lastAsk=ask, openPnlUsd=pnl(sid, p, bid, ask, fee))
            why = exit_reason(sid, c, p, bid, ask, today) if p["in"][:10] != now.date().isoformat() else None   # no same-day round trips
            if why:
                st["trades"].append({**p, "out": nowz, "why": why, "closePrice": bid if sid == "leaps" else ask, "pnlUsd": p["openPnlUsd"],
                                     "returnOnCashPct": round(100 * p["openPnlUsd"] / p["cashUsd"], 2)})
                del st["open"][und]; ev.append(f"{sid}: closed {p['label']}, {why}, {p['openPnlUsd']:+.2f} USD")
    checked = led.setdefault("checked", {})
    if cfg["entryWindowCT"][0] <= hm <= cfg["entryWindowCT"][1]:
        for sid, st in led["strategies"].items():
            c = cfg["strategies"][sid]
            if checked.get(sid) == day:
                continue                                  # one look for new trades a day is enough at these horizons
            failed = False
            for und in c["symbols"]:
                if und in st["open"]:
                    continue
                px, closes = stock.get(und) or (0, [])
                if px <= 0 or len(closes) < 200:
                    ev.append(f"{sid} {und}: no price data"); failed = True; continue
                if px <= sum(closes[-200:]) / 200:
                    ev.append(f"{sid} {und}: below its 200-day average"); continue
                a, b = c["strikeRangePct"]
                try:
                    sn = get_chain(und, "C" if sid == "leaps" else "P", today + timedelta(days=c["minDte"]), today + timedelta(days=c["maxDte"]), px * a / 100, px * b / 100)
                except Exception as e:  # noqa: BLE001
                    ev.append(f"{sid} {und}: quotes failed ({type(e).__name__})"); failed = True; continue
                o, why = pick(sn, sid, c, px, today)
                if not o:
                    ev.append(f"{sid} {und}: {why}"); continue
                price = o["ask"] if sid == "leaps" else o["bid"]
                cash = price * 100 + fee if sid == "leaps" else (o["strike"] - price) * 100 + fee
                label = f"{und} {o['strike']:g}{'C' if sid == 'leaps' else 'P'} {date.fromisoformat(o['expiration']):%b %d %Y}"
                st["open"][und] = {"underlying": und, "label": label, "symbol": o["symbol"], "strike": o["strike"], "expiration": o["expiration"], "delta": o["delta"],
                                   "price": price, "cashUsd": round(cash, 2), "underlyingPx": px, "in": nowz, "openPnlUsd": pnl(sid, {"price": price}, o["bid"], o["ask"], fee)}
                ev.append(f"{sid}: {'bought' if sid == 'leaps' else 'sold'} {label} at {price} (ties up ${cash:,.0f})")
            if not failed:
                checked[sid] = day                        # a data failure is retried on the next pass
    led["leaderboard"] = [row(s, st, cfg["readiness"]) for s, st in led["strategies"].items()]
    led["updatedAt"] = nowz; led["runs"] = (led.get("runs", []) + ([{"t": nowz, "events": ev}] if ev else []))[-60:]
    return ev


def row(sid, st, r):
    t = st["trades"]; w = sum(x["pnlUsd"] for x in t if x["pnlUsd"] > 0); l = -sum(x["pnlUsd"] for x in t if x["pnlUsd"] <= 0)
    cash = [x["cashUsd"] for x in t + list(st["open"].values())]; pf = round(w / l, 2) if l > 0 else None
    return {"id": sid, "name": st["name"], "trades": len(t), "wins": sum(1 for x in t if x["pnlUsd"] > 0),
            "winRatePct": round(100 * sum(1 for x in t if x["pnlUsd"] > 0) / len(t), 1) if t else None, "pnlUsd": round(w - l, 2), "profitFactor": pf,
            "open": len(st["open"]), "openPnlUsd": round(sum(p.get("openPnlUsd") or 0 for p in st["open"].values()), 2),
            "minCashPerTradeUsd": min(cash) if cash else None,
            # evidence only: nothing here switches anything on
            "paperProven": len(t) >= r["minTrades"] and w > l and (pf is None or pf >= r["minProfitFactor"])}


def main():
    global H
    now = datetime.now(timezone.utc)
    if not mktcal.market_open(now):
        print("market closed"); return
    H = {"APCA-API-KEY-ID": os.environ["ALPACA_API_KEY"], "APCA-API-SECRET-KEY": os.environ["ALPACA_API_SECRET"], "User-Agent": "teststock"}
    with open(CONFIG) as f:
        cfg = json.load(f)
    led = new_ledger(cfg)
    if os.path.exists(OUT):
        with open(OUT) as f:
            led = json.load(f)                            # an unreadable ledger must fail, never be replaced by an empty one
    stock, day, hm = {}, now.astimezone(CT).date().isoformat(), now.astimezone(CT).strftime("%H:%M")
    todo = [s for s in cfg["strategies"] if (led.get("checked") or {}).get(s) != day]
    if todo and cfg["entryWindowCT"][0] <= hm <= cfg["entryWindowCT"][1]:
        syms = sorted({x for s in todo for x in cfg["strategies"][s]["symbols"]}); bars, tok = {}, None
        while True:
            d = get(f"https://data.alpaca.markets/v2/stocks/bars?symbols={','.join(syms)}&timeframe=1Day&start={(now - timedelta(days=330)).date()}"
                    f"&feed=iex&limit=10000&adjustment=split" + (f"&page_token={tok}" if tok else ""))
            for s, b in (d.get("bars") or {}).items():
                bars.setdefault(s, []).extend(x["c"] for x in b if x["t"][:10] < day)
            tok = d.get("next_page_token")
            if not tok:
                break
        last = get(f"https://data.alpaca.markets/v2/stocks/trades/latest?symbols={','.join(syms)}&feed=iex").get("trades") or {}
        stock = {s: (float((last.get(s) or {}).get("p") or 0), bars.get(s, [])) for s in syms}
    quotes = lambda ids: get(f"https://data.alpaca.markets/v1beta1/options/snapshots?symbols={','.join(ids)}&feed=indicative").get("snapshots") or {}
    ev = step(led, cfg, now, stock, quotes, chain)
    with open(OUT + ".tmp", "w") as f:
        json.dump(led, f, indent=1); f.write("\n")
    os.replace(OUT + ".tmp", OUT)
    print(json.dumps(ev or ["watching"]))


if __name__ == "__main__":
    main()
