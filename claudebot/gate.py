#!/usr/bin/env python3
"""Trade gate (board order 2026-11-02: "everything runs on GitHub until a trade is ready").

Runs every 15 minutes in market hours in GitHub Actions (free). It replays the live Dip desk's
exact planner (dip_bot.plan, including promoted edges) on Alpaca prices and writes
docs/data/claudebot-gate.json:
  {"needed": true/false, "reasons": [...], "generatedAt", "freshUntil", "marketOpen"}
The Claude trader runs read this first and stop immediately when nothing is needed. Robinhood
remains the authority: a full run re-checks everything live before any order.
Read-only: it never trades and never changes rules.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "docs", "data", "claudebot-gate.json")
CT = ZoneInfo("America/Chicago")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mktcal  # noqa: E402  shared holiday + early-close calendar
HOLIDAYS = mktcal.HOLIDAYS
H = None


def load(p, d=None):
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return d


def get(url):
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=30).read())


def symbol_facts(sym, today):
    start = (datetime.now(timezone.utc) - timedelta(days=420)).date().isoformat()
    bars, tok = [], None
    while True:
        d = get(f"https://data.alpaca.markets/v2/stocks/{sym}/bars?timeframe=1Day&start={start}&adjustment=split&feed=iex&limit=10000" + (f"&page_token={tok}" if tok else ""))
        bars += d.get("bars") or []
        tok = d.get("next_page_token")
        if not tok:
            break
    closes = [b["c"] for b in bars if b["t"][:10] < today]
    trade = get(f"https://data.alpaca.markets/v2/stocks/{sym}/trades/latest?feed=iex")["trade"]
    return {"price": float(trade["p"]), "closes": closes[-260:], "heldQty": 0}


def latest_prices(syms):
    out = {}
    for i in range(0, len(syms), 100):
        d = get("https://data.alpaca.markets/v2/stocks/trades/latest?feed=iex&symbols=" + ",".join(syms[i:i + 100]))
        out.update({k: float(v["p"]) for k, v in (d.get("trades") or {}).items()})
    return out


def option_signals(cfg, scan, now, today, local, prices=None, facts=None):
    """Symbols where the live options desk's dip signal is on right now (same tests as optbuy_bot.plan)."""
    s, sc, rules, hits = cfg["signal"], cfg.get("scan") or {}, cfg.get("rules") or {}, []
    sp_ = importlib.util.spec_from_file_location("db_sig", os.path.join(HERE, "dip_bot.py")); db = importlib.util.module_from_spec(sp_); sp_.loader.exec_module(db)
    w0, w1 = s["windowCT"]
    if not (w0 <= local.strftime("%H:%M") <= w1):
        return []
    cs = rules.get("cheapStock") or {}
    age = (now - datetime.fromisoformat(scan["generatedAt"].replace("Z", "+00:00"))).total_seconds() / 3600 if scan.get("generatedAt") else 999
    if cs.get("enabled", True) and cs.get("boardApproval") and age <= sc.get("maxAgeHours", 100) and scan.get("asOf") and scan["asOf"] < today:
        near = cs["maxStockPrice"] * (1 + sc.get("maxDropPct", 6) / 100)
        watch = [w for w in scan.get("watch", []) if 0 < float((scan["symbols"].get(w) or {}).get("lastClose") or 0) <= near]
        px = prices if prices is not None else (latest_prices(watch) if watch else {})
        for w in watch:
            r_, p_ = scan["symbols"][w], px.get(w)
            if p_ and r_.get("rsiTrigger") and r_["trendFloor"] < p_ < r_["rsiTrigger"] and p_ <= cs["maxStockPrice"]:
                hits.append(w)
    ix = rules.get("index") or {}
    if ix.get("enabled", True) and ix.get("boardApproval"):
        for sym in ix.get("symbols", []):
            f = (facts or {}).get(sym) or symbol_facts(sym, today)
            c = [float(v) for v in f["closes"]][-(s["trendSma"] + 10):] + [float(f["price"])]
            if len(c) > s["trendSma"] and c[-1] > db.sma(c, s["trendSma"]) and db.rsi2(c) < s["rsi2Below"]:
                hits.append(sym)
    return hits


def stop_alerts(rows, market):
    """Held positions trading at or below their stop price while the market is open. The workflow turns each
    one into a GitHub alert to the owner (board 2026-11-11: Robinhood refuses stop orders on fractional shares,
    so a missed Claude run must not leave a stop unseen). Alert only; it never trades."""
    if not market:
        return []
    return [{"symbol": r["symbol"], "entryPrice": r["entryPrice"], "stopPrice": r["stopPrice"], "lastPrice": r["lastPrice"],
             "boughtThisSession": r.get("boughtThisSession", False)}
            for r in rows if r.get("lastPrice") is not None and r["lastPrice"] <= r["stopPrice"]]


# Board 2026-12-20 ("Smarter gate"): how close a held Dip position must be to a sell level or its stop
# before the gate asks for a full Robinhood run, and how long the opening and closing check windows are.
NEAR_SELL_PCT = 0.3        # within 0.3% below the sell level (about one 5-minute move)
NEAR_STOP_PCT = 0.3        # within 0.3% above the stop price
OPEN_CHECK_MIN = 35        # 8:30-9:05 CT: the 8:44 run reconciles positions and orders
CLOSE_CHECK_MIN = 35       # the last 35 minutes: the 2:44 run
EARLY_CLOSE_CHECK_MIN = 50 # on a noon early close, the 11:14 run is the last one
SCHEDULED = "Dip holding: scheduled "


def holding_reasons(held, rows, now, market, outlook_error=None):
    """Reasons a held Dip position needs a full broker run right now (empty list = it can wait).

    Fails safe: no outlook, a missing row, a missing price or an unknown rule all ask for a full run.
    A sell that is actually due (including the Dip rule's RSI(2) bounce) is caught by the planner replay."""
    if not market or not held:
        return []
    loc = now.astimezone(CT)
    since_open = loc.hour * 60 + loc.minute - mktcal.OPEN_MIN
    to_close = mktcal.minutes_to_close(now)
    out = []
    if since_open < OPEN_CHECK_MIN:
        out.append(SCHEDULED + "opening check: verify broker position, open orders and protective exits")
    early = mktcal.close_minute(loc.date()) != mktcal.CLOSE_MIN
    if to_close is not None and to_close <= (EARLY_CLOSE_CHECK_MIN if early else CLOSE_CHECK_MIN):
        out.append(SCHEDULED + "closing check: verify broker position, open orders and protective exits")
    if outlook_error is not None or rows is None:
        return out + ["Dip holding: exit outlook unavailable; full run checks live"]
    by_sym = {r.get("symbol"): r for r in rows}
    session = loc.date().isoformat()
    for p in held:
        r = by_sym.get(p["symbol"])
        if not r or r.get("lastPrice") is None or not (r.get("sellAt") or {}).get("price") or not r.get("stopPrice"):
            out.append(f"Dip holding: {p['symbol']} price or levels unavailable; full run checks live"); continue
        if r.get("rule") not in ("double7", "down3", "dip"):
            out.append(f"Dip holding: {p['symbol']} rule {r.get('rule')} not modelled; full run checks live"); continue
        if r.get("boughtThisSession"):
            continue                                   # sell checks start next session
        px, lvl, stop = float(r["lastPrice"]), float(r["sellAt"]["price"]), float(r["stopPrice"])
        if px >= lvl * (1 - NEAR_SELL_PCT / 100):
            out.append(f"Dip holding: {p['symbol']} near its sell level (${px:.2f} vs ${lvl:.2f})")
        if px <= stop * (1 + NEAR_STOP_PCT / 100):
            out.append(f"Dip holding: {p['symbol']} near its stop (${px:.2f} vs ${stop:.2f})")
        if r.get("timeLimit") and r["timeLimit"] <= session:
            out.append(f"Dip holding: {p['symbol']} reached its time limit")
    return out


# Board 2026-12-20 ("Smarter gate"): a buy signal that the last full run already looked at and passed on
# (no free cash, no option that fits) used to make every hourly run repeat the same check. Such a repeat
# now waits up to RECHECK_MIN minutes after that run. New signals, sells, stops, holding checks and
# failed checks never wait.
RECHECK_MIN = 120
INFO_ONLY = ("crypto position held",)


def _ts(v):
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except Exception:  # noqa: BLE001
        return None


def last_full_run(ledgers):
    """Time of the newest full Claude run: every full run logs to the Dip and options-buying ledgers."""
    ts = [_ts((led.get("runs") or [{}])[-1].get("t")) for led in ledgers if isinstance(led, dict) and led.get("runs")]
    ts = [t for t in ts if t]
    return max(ts) if ts else None


def _signal_keys(r):
    """Per-symbol keys for a repeatable buy signal, so a list that gains or loses a symbol between checks
    does not count the others as new. None = not repeatable (never waits)."""
    if r.startswith("options desk: dip signal on "):
        return ["opt:" + x.strip() for x in r[len("options desk: dip signal on "):].split(",") if x.strip()]
    if r.startswith("Dip desk: buy "):
        return ["dip:" + r[len("Dip desk: buy "):].split(" ")[0]]
    return None


def throttle(reasons, since_prev, last_run, now):
    """Split reasons into (now, waiting, since). since maps each signal key seen this session to when it first appeared.
    A repeatable reason waits only if every symbol in it was already there before the last full run."""
    today = now.astimezone(CT).date()
    # remember every signal seen this session, so one that flickers off for a check is not new again
    since = {k: v for k, v in (since_prev or {}).items() if _ts(v) and _ts(v).astimezone(CT).date() == today}
    keep, wait = [], []
    fresh = last_run is not None and (now - last_run) < timedelta(minutes=RECHECK_MIN)
    for r in reasons:
        keys = _signal_keys(r)
        if keys is None:
            keep.append(r); continue
        seen = True
        for k in keys:
            first = _ts((since_prev or {}).get(k)) or now
            since[k] = first.isoformat().replace("+00:00", "Z")
            seen = seen and fresh and first < last_run
        (wait if seen else keep).append(r)
    return keep, wait, since


def is_buy_signal(r):
    """A reason that only asks for a new buy. Sells, stops, holding checks and failed checks are not."""
    return r.startswith(("options desk: dip signal on ", "Dip desk: buy ")) or (r.startswith("crypto trend desk: ") and r.endswith("(buy check)"))


def drop_locked_buys(reasons, locked):
    """(reasons to act on, buy signals the governor's lock would deny anyway)."""
    if not locked:
        return reasons, []
    return [r for r in reasons if not is_buy_signal(r)], [r for r in reasons if is_buy_signal(r)]


def main():
    global H
    H = {"APCA-API-KEY-ID": os.environ["ALPACA_API_KEY"], "APCA-API-SECRET-KEY": os.environ["ALPACA_API_SECRET"], "User-Agent": "teststock"}
    now = datetime.now(timezone.utc)
    if os.environ.get("GATE_TEST_NOW"):               # test mode: pretend it is this time (writes nothing)
        now = datetime.fromisoformat(os.environ["GATE_TEST_NOW"].replace("Z", "+00:00"))
    local = now.astimezone(CT); today = local.date().isoformat()
    market = mktcal.market_open(now)
    # Closed (night, weekend, holiday, after an early close): nothing can trade until the next open, so the
    # gate stays valid until then and hourly Claude runs stop instead of re-checking Robinhood all day.
    fresh = now + timedelta(minutes=45) if market else max(now + timedelta(minutes=45), mktcal.next_open(now))
    out = {"generatedAt": now.isoformat().replace("+00:00", "Z"), "freshUntil": fresh.isoformat().replace("+00:00", "Z"),
           "marketOpen": market, "needed": False, "reasons": [], "checked": []}
    sp = importlib.util.spec_from_file_location("db", os.path.join(HERE, "dip_bot.py")); db = importlib.util.module_from_spec(sp); sp.loader.exec_module(db)
    cfg, led = db.load(db.CONFIG), db.load(db.LEDGER)
    held = db.positions(led)
    # A held Dip position used to make every run a full Robinhood check, even when nothing could sell.
    # Board 2026-12-20 ("Smarter gate"): the full check now happens at the opening and closing runs, or
    # when a holding is close to its sell level, its stop or its time limit (holding_reasons, below the
    # outlook). The planner replay further down still calls a run the moment a sell is actually due.
    # other live desks that need Robinhood attention whenever they hold something
    _oled = load(os.path.join(ROOT, "docs", "data", "claudebot-optbuy-ledger.json"), {}) or {}
    _ocfg = load(os.path.join(HERE, "optbuy_config.json"), {}) or {}
    _oheld = _oled.get("positions") if _oled.get("positions") is not None else ([_oled["open"]] if _oled.get("open") else [])
    if _oheld:
        out["needed"] = True; out["reasons"].append("options-buying desk holds an option (manage its exit)")
    if market and _ocfg.get("enabled") and len(_oheld) < int((_ocfg.get("risk") or {}).get("maxOpenPositions", 1)) and (load(os.path.join(HERE, "optbuy_config.json"), {}) or {}).get("enabled"):
        # Board 2026-11-11: the options desk buys all day, so check its dip signals here on live prices and
        # call the trader the moment one appears. Read-only; the trader re-checks everything at Robinhood.
        try:
            hits = option_signals(load(os.path.join(HERE, "optbuy_config.json"), {}), load(os.path.join(ROOT, "docs", "data", "claudebot-optbuy-scan.json"), {}) or {},
                                  now, today, local)
            out["optionSignals"] = hits
            if hits:
                out["needed"] = True; out["reasons"].append("options desk: dip signal on " + ", ".join(hits[:6]))
        except Exception as e:  # noqa: BLE001
            out["needed"] = True; out["reasons"].append(f"options signal check failed ({str(e)[:60]}); full run checks live")
    _cled = load(os.path.join(ROOT, "docs", "data", "claudebot-ledger.json"), {}) or {}
    _ccfg = load(os.path.join(HERE, "config.json"), {}) or {}
    _tc = _ccfg.get("trend") or {}
    _csig = {c["symbol"]: c for c in (load(os.path.join(ROOT, "docs", "data", "claudebot-signal.json"), {}) or {}).get("coins", [])}
    if _cled.get("open"):
        _p = _cled["open"]; _dt = (_csig.get(_p.get("symbol")) or {}).get("dailyTrend") or {}
        if market and _p.get("rule") == "trend50" and _dt.get("above") is False and _dt.get("day", "") >= (_p.get("enteredAt") or "")[:10]:
            out["needed"] = True; out["reasons"].append(f"crypto trend desk: {_p['symbol']} closed below its average (sell)")
        else:
            out["reasons"].append("crypto position held (its stop rests at Robinhood; checked on full runs)")
    elif market and _ccfg.get("enabled") and _tc.get("enabled"):
        # Board 2026-12-05: the crypto trend desk buys on weekday runs when a coin's daily close is above its average.
        ups = [s for s in _tc.get("symbols") or [] if ((_csig.get(s) or {}).get("dailyTrend") or {}).get("above")]
        if ups:
            out["needed"] = True; out["reasons"].append("crypto trend desk: " + ", ".join(ups) + " above its 50-day average (buy check)")
    if market:
        facts = {"now": out["generatedAt"], "marketOpen": True, "accountValue": 117.0, "buyingPower": 112.0, "symbols": {}}
        news = load(os.path.join(ROOT, "docs", "data", "claudebot-news.json"), {}) or {}
        if news.get("flags"):                         # Nova's news veto: no NEW buys in flagged funds
            facts["skip"] = sorted(news["flags"]); out["newsFlags"] = news["flags"]
        for p in held:     # assume still held at the broker; the full run reconciles
            pass
        for _ in range(40):
            plan = db.plan(facts, cfg, led)["actions"][0]
            if plan["do"] == "need_symbol":
                s = plan["symbol"]
                try:
                    facts["symbols"][s] = symbol_facts(s, today)
                except Exception as e:  # noqa: BLE001
                    out["needed"] = True; out["reasons"].append(f"price data for {s} unavailable ({e}); full run checks live"); break
                if any(p["symbol"] == s for p in held):
                    facts["symbols"][s]["heldQty"] = 1.0
                out["checked"].append(s); continue
            if plan["do"] in ("buy", "sell"):
                out["needed"] = True
                out["reasons"].append(f"Dip desk: {plan['do']} {plan['symbol']} ({plan.get('reason') or plan.get('why', '')})")
            else:
                out["note"] = plan.get("reason", "")
            break
    # Exit outlook for the site: what each holding is waiting for, in prices and dates. Read-only and
    # wrapped so that it can never change or break the gate decision above.
    try:
        sp2 = importlib.util.spec_from_file_location("outlook", os.path.join(HERE, "outlook.py")); ol = importlib.util.module_from_spec(sp2); sp2.loader.exec_module(ol)
        sess = ol.session_date(local, HOLIDAYS)
        rows = []
        for p in held:
            sf = (facts["symbols"].get(p["symbol"]) if market else None) or symbol_facts(p["symbol"], sess.isoformat())
            rows.append(ol.exit_outlook(p, sf["closes"], sf["price"], cfg, sess, HOLIDAYS))
        out["outlook"] = {"session": sess.isoformat(), "positions": rows}
        out["stopAlerts"] = stop_alerts(rows, market)
    except Exception as e:  # noqa: BLE001
        out["outlookError"] = str(e)[:120]
    hr = holding_reasons(held, out.get("outlook", {}).get("positions") if "outlook" in out else None,
                         now, market, out.get("outlookError"))
    if hr:
        out["needed"] = True
        out["reasons"].extend(hr)
    # 2026-12-22: while the governor locks live buys, a buy signal cannot become an order: don't wake a run for it.
    import buy_lock
    out["buysLocked"] = buy_lock.locked()
    out["reasons"], blocked = drop_locked_buys(out["reasons"], out["buysLocked"])
    if blocked:
        out["blockedByLock"] = blocked
    prev = load(OUT, {}) or {}
    keep, wait, since = throttle(out["reasons"], prev.get("signalSince"), last_full_run(
        [load(os.path.join(ROOT, "docs", "data", f), {}) for f in ("claudebot-dip-ledger.json", "claudebot-optbuy-ledger.json")]), now)
    out["signalSince"] = since
    if wait:
        out["waiting"] = wait
    out["needed"] = any(not r.startswith(INFO_ONLY) for r in keep)
    # Call Claude right away when a trade is ready (board order 2026-11-02). At most once per 40 min
    # for the same reasons, so one signal never starts a pile of runs. The workflow does the call
    # AFTER pushing this file, so the called run reads needed=true.
    last_at, last_why = prev.get("lastCallAt"), prev.get("lastCallReasons")
    out["lastCallAt"], out["lastCallReasons"] = last_at, last_why
    stale = not last_at or now - datetime.fromisoformat(last_at.replace("Z", "+00:00")) > timedelta(minutes=40)
    # The opening and closing checks are what the 8:44 / 2:14 / 2:44 scheduled runs are for: no extra call.
    call_reasons = [r for r in keep if not r.startswith(SCHEDULED) and not r.startswith(INFO_ONLY)]
    out["callClaude"] = bool(call_reasons and out["needed"] and market and (stale or last_why != call_reasons))
    if out["callClaude"]:
        out["lastCallAt"], out["lastCallReasons"] = out["generatedAt"], call_reasons
    if os.environ.get("GATE_TEST_NOW"):
        print("TEST", json.dumps(out)); return
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1); f.write("\n")
    print(json.dumps({k: out[k] for k in ("marketOpen", "needed", "reasons", "callClaude")}))


if __name__ == "__main__":
    main()
