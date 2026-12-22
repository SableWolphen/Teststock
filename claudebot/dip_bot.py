#!/usr/bin/env python3
"""ClaudeBot Dip desk: buy short, sharp dips in index ETFs that are in uptrends.

Rule (from claudebot-dip-backtest.json, chosen on 2023-24 and confirmed on 2025-26):
  BUY  in the last hourly run before the close (14:00-14:59 CT) when RSI(2) < 5 and price > 200-day SMA
  SELL in that same window on a later day when price > 5-day SMA or RSI(2) > 70, or after 10 trading days
  STOP any run on a later day if price <= entry * (1 - 5%)
Up to maxOpenPositions at once (one per ETF), $25 fractional market orders; when the options desk is flat,
enough cash stays free for it to open its spread. Never sells shares it didn't buy.

  python claudebot/dip_bot.py plan dfacts.json
  python claudebot/dip_bot.py open  --symbol SPY --price 741.2 --usd 25.00
  python claudebot/dip_bot.py close --symbol SPY --price 752.1 --reason bounce
  python claudebot/dip_bot.py log   --action hold --detail "..."

dfacts.json: {"now", "marketOpen", "accountValue", "buyingPower",
              "symbols": {"SPY": {"price": 758.3, "closes": [... >= 201 completed daily closes, oldest first ...],
                                  "heldQty": 0.033}}}     # heldQty = shares_available_for_sells (0 if none)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CONFIG = os.path.join(HERE, "dip_config.json")
LEDGER = os.path.join(ROOT, "docs", "data", "claudebot-dip-ledger.json")
CT = ZoneInfo("America/Chicago")


def load(p):
    with open(p) as f:
        return json.load(f)


def save(p, d):
    with open(p, "w") as f:
        json.dump(d, f, indent=1); f.write("\n")


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def iso(d):
    return d.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def rsi2(c):
    g = l = 0.0
    for i in range(1, len(c)):
        d = c[i] - c[i - 1]; up, dn = max(d, 0), max(-d, 0)
        if i <= 2: g += up / 2; l += dn / 2
        else: g = (g + up) / 2; l = (l + dn) / 2
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def sma(c, n):
    return sum(c[-n:]) / n


OPTIONS_LEDGER = os.path.join(ROOT, "docs", "data", "claudebot-options-ledger.json")
OPTBUY_LEDGER = os.path.join(ROOT, "docs", "data", "claudebot-optbuy-ledger.json")
OPTBUY_CONFIG = os.path.join(ROOT, "claudebot", "optbuy_config.json")


def options_open():
    """True when no cash needs holding back for an options desk: neither the options-buying desk nor
    the spread desk is live and flat. (2026-12-22: this only looked at the spread desk, which has been
    paper since 2026-11-20, so the board's 2026-11-25 "$25 always kept free for the options desk" was
    never applied and dip buys left the live options-buying desk about $8.)"""
    if optbuy_waiting():
        return False
    try:
        o = load(OPTIONS_LEDGER)
        return o.get("mode") != "live" or bool(o.get("open"))
    except Exception:  # noqa: BLE001
        return True    # unknown: don't hold cash back, the broker's buying power is the limit


def optbuy_waiting():
    """True when the live options-buying desk is switched on and holds nothing, so it may need its cash."""
    try:
        return bool(load(OPTBUY_CONFIG).get("enabled")) and not positions(load(OPTBUY_LEDGER))
    except Exception:  # noqa: BLE001
        return False


def cash_reserve(r, account_value):
    """Cash a dip buy must leave behind. Nothing extra is held back while the account is under the
    options desk's own pause floor, because that desk cannot buy then."""
    base = r["minBuyingPowerAfterUsd"]
    if options_open():
        return base
    try:
        if optbuy_waiting() and account_value < float(load(OPTBUY_CONFIG)["risk"]["pauseBelowAccountValueUsd"]):
            return base
    except Exception:  # noqa: BLE001
        pass
    return max(base, r.get("reserveForOptionsUsd", 0))


def positions(led):
    if led.get("positions") is not None:
        return led["positions"]
    return [led["open"]] if led.get("open") else []


def save_led(led, ps):
    led["positions"] = ps; led["open"] = ps[0] if ps else None    # "open" kept for the site
    save(LEDGER, led)


def trading_days_between(a: date, b: date):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import mktcal   # holidays are not trading days (the "day 10" exit counted Thanksgiving)
    return mktcal.trading_days_between(a, b)


EDGE_RB_TRADES, EDGE_RB_MIN_PF = 10, 1.0   # same numbers as edge_promote.RB_TRADES and its PF < 1.0 test


def edge_rollback_due(led, rule):
    """CEO 2026-12-13. An edge rule (Double 7s, 3 down days) with 10+ closed live trades and profit factor
    < 1.0 is switched off by edge_promote.py, but that only runs after the close. Until it does, the planner
    proposes no new buy under that rule. Same P&L and PF test as edge_promote.run. Only ever blocks a buy;
    exits of open positions are unaffected. Returns a reason string, or None."""
    xs = [float(t.get("pnlUsd") or 0) for t in (led.get("trades") or []) if t.get("rule") == rule]
    if len(xs) < EDGE_RB_TRADES:
        return None
    w = sum(x for x in xs if x > 0); lo = -sum(x for x in xs if x <= 0)
    f = w / lo if lo > 0 else (99.0 if w > 0 else 0.0)
    return f"{rule} rolled back: {len(xs)} live trades, PF {f:.2f} < {EDGE_RB_MIN_PF}" if f < EDGE_RB_MIN_PF else None


def _plan(facts, cfg, led):
    now = ts(facts["now"]); local = now.astimezone(CT)
    e, x, r = cfg["entry"], cfg["exit"], cfg["risk"]
    none = lambda why: {"actions": [{"do": "none", "reason": why}]}
    if not facts.get("marketOpen"):
        return none("market closed")
    w0, w1 = (time.fromisoformat(t) for t in e["windowCT"])
    in_window = w0 <= local.time() <= w1
    syms = facts.get("symbols", {})
    held = positions(led)
    holds = []
    for pos in held:                                   # exits first, one action per plan
        s = syms.get(pos["symbol"])
        if not s:
            return {"actions": [{"do": "need_symbol", "symbol": pos["symbol"]}]}
        px, hq = float(s["price"]), float(s.get("heldQty") or 0)
        qty = round(min(hq, pos["usd"] / pos["entryPrice"]), 6)
        if hq <= 0:
            return {"actions": [{"do": "record_broker_close", "symbol": pos["symbol"], "note": "position gone at broker: find the filled sell and record it"}]}
        entered = ts(pos["enteredAt"]).astimezone(CT).date()
        if entered == local.date():
            holds.append(f"{pos['symbol']} bought today (exits start tomorrow)"); continue
        why = None
        if px <= pos["entryPrice"] * (1 - x["stopPct"] / 100):
            why = "stop"
        elif in_window:
            c = [float(v) for v in s["closes"]] + [px]
            rule = pos.get("rule", "dip"); er = (cfg.get("edges") or {}).get(rule, {})
            if rule == "double7" and px >= max(c[-er.get("k", 7):]):
                why = "7-day high"
            elif rule == "down3" and px > c[-2]:
                why = "up close"
            elif rule == "dip" and (px > sma(c, x["smaBounce"]) or rsi2(c) > x["rsi2Above"]):
                why = "bounce"
            elif trading_days_between(entered, local.date()) >= (er.get("maxHoldDays") or x["maxHoldDays"]):
                why = "time"
        if why:
            return {"actions": [{"do": "sell", "symbol": pos["symbol"], "quantity": f"{qty:.6f}", "reason": why}]}
        holds.append(f"{pos['symbol']} from {pos['entryPrice']} (now {px}, {100 * (px / pos['entryPrice'] - 1):+.2f}%)")
    def none(why):
        return {"actions": [{"do": "none", "reason": ("holding " + "; ".join(holds) + ". " if holds else "") + why}]}
    if len(held) >= r["maxOpenPositions"]:
        return none(f"at the {r['maxOpenPositions']}-position limit")
    if not cfg.get("enabled", True):
        return none("dip desk disabled")
    b0, b1 = (time.fromisoformat(t) for t in e.get("buyWindowCT", e["windowCT"]))
    if not (b0 <= local.time() <= b1):
        return none(f"entries only {e.get('buyWindowCT', e['windowCT'])[0]}-{e.get('buyWindowCT', e['windowCT'])[1]} CT")
    if float(facts.get("accountValue", 0)) < r["pauseBelowAccountValueUsd"]:
        return none("account below the pause floor")
    bp = float(facts.get("buyingPower", 0))
    size = round(max(r["positionUsd"], float(facts.get("accountValue", 0)) * r.get("positionPctOfAccount", 0) / 100), 2)   # grows with the account
    reserve = cash_reserve(r, float(facts.get("accountValue", 0)))
    if bp - size < reserve:
        return none("not enough free cash" + ("" if options_open() else f" (keeping ${reserve:.0f} free for the options desk)"))
    looked, hits = [], []
    skip = set(facts.get("skip") or [])   # news veto for this run (EXECUTOR news check)
    # Recovery guard (CEO 2026-11-08): shares the broker holds that the ledger does not record mean an
    # earlier run may have filled mid-order (or the board bought by hand). Never buy that symbol again
    # until the books are reconciled; other symbols are unaffected. Only ever blocks a buy.
    mine = {p["symbol"] for p in held}
    for sym, s_ in syms.items():
        try:
            q_ = float(s_.get("heldQty") or 0)
            unrec = sym not in mine and (q_ > 0 or q_ != q_ or q_ in (float("inf"), float("-inf")))
        except (TypeError, ValueError):
            unrec = True
        if unrec:
            skip.add(sym); looked.append(f"{sym} held at the broker but not in the Dip ledger: reconcile before buying")
    for sym in cfg["symbols"]:
        s = syms.get(sym)
        if sym in mine or sym in skip:
            continue
        if not s:
            return {"actions": [{"do": "need_symbol", "symbol": sym}]}
        c = [float(v) for v in s["closes"]][-(e["trendSma"] + 10):] + [float(s["price"])]
        if len(c) < e["trendSma"] + 1:
            looked.append(f"{sym} needs {e['trendSma']} days of history"); continue
        rv, tr = rsi2(c), sma(c, e["trendSma"])
        looked.append(f"{sym} RSI2 {rv:.0f}{'' if c[-1] > tr else ' (below 200d)'}")
        if c[-1] > tr and rv < e["rsi2Below"]:
            hits.append((sym, rv))
    hit_rule = {h[0]: "dip" for h in hits}
    for rule, er in (cfg.get("edges") or {}).items():
        if not er.get("enabled"):
            continue                                       # switched on only by edge_promote.py once paper-proven
        rb = edge_rollback_due(led, rule)
        if rb:
            looked.append(rb); continue                    # CEO 2026-12-13: no buy between the rollback point and edge_promote's evening run
        for sym in er.get("symbols", []):
            if sym in hit_rule or sym in skip or sym in {p["symbol"] for p in held}:
                continue
            s = syms.get(sym)
            if not s:
                return {"actions": [{"do": "need_symbol", "symbol": sym}]}
            c = [float(v) for v in s["closes"]][-(e["trendSma"] + 10):] + [float(s["price"])]
            if len(c) < e["trendSma"] + 1 or c[-1] <= sma(c, e["trendSma"]):
                continue
            k = er.get("k", 7)
            if (rule == "double7" and c[-1] <= min(c[-k:])) or (rule == "down3" and all(c[-1 - j] < c[-2 - j] for j in range(er.get("n", 3)))):
                hits.append((sym, rsi2(c))); hit_rule[sym] = rule; looked.append(f"{sym} {rule} signal")
    if not hits:
        return none("no dip today: " + ", ".join(looked))
    sym, rv = hits[0]                                   # strongest ETF first (config order)
    tr_ = led.get("trades") or []
    brake = len(tr_) >= 3 and all(t["pnlUsd"] < 0 for t in tr_[-3:])   # loss brake: 3 losing trades in a row -> back to small size until a win
    if r.get("deployAllCash") and not brake:
        # board order: don't sit in cash when there is something to buy -> split free cash across today's signals
        slots = min(len(hits), r["maxOpenPositions"] - len(held))
        size = round(max(size, (bp - reserve) / max(slots, 1)), 2)   # board 2026-11-25: keep the options reserve free
        size = min(size, round(bp - reserve, 2))
        if size < 1:
            return none("not enough free cash")
    # Never propose more than the independent governor can authorize.
    # Keep the original $25 minimum and 20% position sizing policy; excess
    # buying power remains cash if too few qualifying symbols are available.
    account_value = float(facts.get("accountValue", 0))
    pct = min(float(r.get("positionPctOfAccount", 0)), 25)
    pct_cap = account_value * pct / 100
    if pct >= 25:
        pct_cap -= 0.01   # 2026-12-12: a cent under the governor's hard 25% line, so a cent of account drift can't push it over
    approved_cap = min(5000.0, max(float(r["positionUsd"]), pct_cap))
    # Round DOWN to the cent: rounding 25% of $67.07 ($16.7675) up to $16.77 put the buy over the governor's
    # hard 25% ceiling, and the governor denied 7 dip buys on Dec 9 and Dec 11 2026 for that reason alone.
    size = __import__("math").floor(min(size, approved_cap, bp - reserve) * 100 + 1e-9) / 100
    if not all(__import__("math").isfinite(v) for v in (account_value, bp, size, approved_cap)):
        return none("invalid account values or proposed size")
    if size < float(r["positionUsd"]):
        return none("insufficient eligible buying power for the approved minimum")
    rule = hit_rule.get(sym, "dip")
    return {"actions": [{"do": "buy", "symbol": sym, "rule": rule, "dollarAmount": f"{size:.2f}", "pctOfAccount": round(100 * size / max(float(facts.get("accountValue", 0)), 1), 1),
                         "why": (f"{sym} RSI(2) {rv:.1f} < {e['rsi2Below']} above its 200-day average" if rule == "dip" else f"{sym} {rule} signal (paper-proven edge) above its 200-day average") + ("; loss brake on (3 losses in a row): small size until a win" if brake else f"; {len(hits)} signals today, free cash split between them" if r.get("deployAllCash") else "")}]}



def plan(facts, cfg, led, risk_state=None, buys_locked=False):
    """Loss limits (board 2026-12-11): while the governor's daily loss limit or loss brake is on, the
    planner proposes no new dip or park buys (and so never sells the park to fund a buy that would be
    denied). Exits are unaffected. The live `plan` command passes docs/data/claudebot-risk-state.json;
    callers that pass no risk_state (paper desks, research) are not braked."""
    res = _plan_park(facts, cfg, led)
    a = res["actions"][0]
    if buys_locked and a.get("do") in ("buy", "buy_park", "sell_park"):
        # 2026-12-22: the governor denies every buy while live admission is locked, so never sell the park for one
        return {"actions": [{"do": "none", "reason": "live buys are locked by the risk governor (exits still run)"}]}
    if risk_state is not None and a.get("do") in ("buy", "buy_park", "sell_park"):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import governor
        st = risk_state
        try:
            av = float(facts.get("accountValue") or 0)
            why = governor.buy_brake(st, av, ts(facts["now"]))
        except Exception:  # noqa: BLE001
            why = []
        if why:
            return {"actions": [{"do": "none", "reason": "paused by loss limits: " + "; ".join(why)}]}
    return res


def _plan_park(facts, cfg, led):
    """Board 2026-11-20 ("make as much money as possible by holding"): idle cash is parked in a broad
    market fund (risk.park.symbol, VOO) instead of sitting at $0 return. When a dip signal needs the
    money, the park is sold first; whatever is left over after the day's dip buys is parked again.
    Exits of dip positions always come first. The park is the board's long-term holding, kept in
    led["park"] (separate from dip positions), with no stop: it is the "hold the market" sleeve."""
    pk = (cfg.get("risk") or {}).get("park") or {}
    if not pk.get("enabled"):
        return _plan(facts, cfg, led)
    psym, P = pk["symbol"], led.get("park")
    syms = facts.get("symbols", {})
    bp = float(facts.get("buyingPower", 0))
    pval = 0.0
    if P:
        s = syms.get(psym)
        if not s or s.get("price") is None:
            return {"actions": [{"do": "need_symbol", "symbol": psym}]}
        pval = float(s["price"]) * min(float(P["qty"]), float(s.get("heldQty") or 0))
    core_syms = {k: v for k, v in syms.items() if k != psym}   # the park is not an unrecorded dip holding
    res = _plan({**facts, "symbols": core_syms, "buyingPower": bp + pval}, cfg, led)
    a = res["actions"][0]
    if a["do"] == "buy" and float(a["dollarAmount"]) > bp - cash_reserve(cfg["risk"], float(facts.get("accountValue", 0))) + 0.005:
        if not P or pval <= 0:
            return _plan(facts, cfg, led)
        q = min(float(P["qty"]), float(syms[psym].get("heldQty") or 0))
        return {"actions": [{"do": "sell_park", "symbol": psym, "quantity": f"{q:.6f}",
                             "reason": f"free cash for a {a['symbol']} {a.get('rule', 'dip')} buy (${a['dollarAmount']})"}]}
    if a["do"] == "none" and not any(w in a.get("reason", "") for w in ("market closed", "reconcile", "disabled", "paused", "invalid")):   # never park while books need reconciling
        spare = round(bp - max(cfg["risk"]["minBuyingPowerAfterUsd"], float(pk.get("keepCashUsd", 0))), 2)   # keep cash for the options desk
        if spare >= float(pk.get("minUsd", 2)):
            return {"actions": [{"do": "buy_park", "symbol": psym, "dollarAmount": f"{spare:.2f}",
                                 "why": f"no dip trade needs the cash right now; holding the market ({psym}) instead of $0 in cash. " + a.get("reason", "")}]}
    return res

def main(argv=None):
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("facts")
    p = sub.add_parser("open"); p.add_argument("--symbol", required=True); p.add_argument("--price", type=float, required=True); p.add_argument("--usd", type=float, required=True); p.add_argument("--pct", type=float, default=None); p.add_argument("--rule", default="dip")
    p = sub.add_parser("close"); p.add_argument("--symbol", required=True); p.add_argument("--price", type=float, required=True); p.add_argument("--reason", required=True)
    # partial sale ordered by the board (e.g. trim to 25% of the account): book the sold part as a finished trade, keep the rest open
    p = sub.add_parser("trim"); p.add_argument("--symbol", required=True); p.add_argument("--price", type=float, required=True)
    p.add_argument("--qty", type=float, required=True); p.add_argument("--account-value", type=float, required=True); p.add_argument("--reason", required=True)
    p = sub.add_parser("park-open"); p.add_argument("--price", type=float, required=True); p.add_argument("--qty", type=float, required=True); p.add_argument("--usd", type=float, required=True)
    p = sub.add_parser("park-close"); p.add_argument("--price", type=float, required=True); p.add_argument("--qty", type=float, required=True); p.add_argument("--reason", required=True)
    p = sub.add_parser("log"); p.add_argument("--action", required=True); p.add_argument("--detail", default="")
    p = sub.add_parser("mark"); p.add_argument("facts")
    a = ap.parse_args(argv)
    cfg = load(CONFIG)
    led = load(LEDGER) if os.path.exists(LEDGER) else {"schemaVersion": 1, "mode": "live", "open": None, "trades": [], "runs": []}
    now = datetime.now(timezone.utc)
    def log(act, det):
        led.setdefault("runs", []).append({"t": iso(now), "action": act, "detail": det}); led["runs"] = led["runs"][-60:]
    if a.cmd == "plan":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import governor
        import buy_lock
        print(json.dumps(plan(load(a.facts), cfg, led, governor.load(governor.STATE_FILE, {}) or {}, buy_lock.locked()), indent=1)); return 0
    ps = positions(led)
    if a.cmd in ("park-open", "park-close"):
        psym = cfg["risk"]["park"]["symbol"]; P = led.get("park")
        if a.cmd == "park-open":
            q0, c0 = (float(P["qty"]), float(P["costUsd"])) if P else (0.0, 0.0)
            led["park"] = {"symbol": psym, "qty": round(q0 + a.qty, 6), "costUsd": round(c0 + a.usd, 2),
                           "avgPrice": round((c0 + a.usd) / (q0 + a.qty), 4), "since": (P or {}).get("since") or iso(now)}
            log("park-buy", f"parked ${a.usd:.2f} in {psym} at {a.price}")
        else:
            if not P:
                print("ERROR: nothing parked", file=sys.stderr); return 2
            q = min(a.qty, float(P["qty"])); cost = float(P["costUsd"]) * q / float(P["qty"])
            pnl = round(q * a.price - cost, 2)
            led.setdefault("trades", []).append({"label": psym, "symbol": psym, "enteredAt": P["since"], "exitedAt": iso(now), "entryPrice": P["avgPrice"],
                                                 "exitPrice": a.price, "usd": round(cost, 2), "rule": "park", "returnPct": round(100 * (a.price / P["avgPrice"] - 1), 3),
                                                 "pnlUsd": pnl, "reason": a.reason})
            rest = round(float(P["qty"]) - q, 6)
            led["park"] = None if rest <= 1e-6 else {**P, "qty": rest, "costUsd": round(float(P["costUsd"]) - cost, 2)}
            log("park-sell", f"sold {psym} at {a.price} ({pnl:+.2f}): {a.reason}")
        save_led(led, ps); return 0
    if a.cmd == "open":
        if any(p_["symbol"] == a.symbol for p_ in ps):
            print(f"ERROR: already holding {a.symbol}", file=sys.stderr); return 2
        if len(ps) >= cfg["risk"]["maxOpenPositions"]:
            print("ERROR: position limit reached", file=sys.stderr); return 2
        ps.append({"symbol": a.symbol, "entryPrice": a.price, "usd": round(a.usd, 2), "pctOfAccount": a.pct, "rule": a.rule, "enteredAt": iso(now)})
        led["startedAt"] = led.get("startedAt") or iso(now)
        log("buy", f"bought ${a.usd:.2f} of {a.symbol} at {a.price}"); save_led(led, ps); return 0
    if a.cmd == "close":
        p_ = next((x for x in ps if x["symbol"] == a.symbol), None)
        if not p_:
            print(f"ERROR: no open {a.symbol} position", file=sys.stderr); return 2
        ret = 100 * (a.price / p_["entryPrice"] - 1)
        led["trades"].append({"label": p_["symbol"], "symbol": p_["symbol"], "enteredAt": p_["enteredAt"], "exitedAt": iso(now), "entryPrice": p_["entryPrice"],
                              "exitPrice": a.price, "usd": p_["usd"], "rule": p_.get("rule", "dip"), "returnPct": round(ret, 3), "pnlUsd": round(p_["usd"] * ret / 100, 2), "reason": a.reason})
        ps.remove(p_); log("sell", f"sold {p_['symbol']} at {a.price} ({ret:+.2f}%, {a.reason})"); save_led(led, ps); return 0
    if a.cmd == "trim":
        p_ = next((x for x in ps if x["symbol"] == a.symbol), None)
        held = p_ and p_["usd"] / p_["entryPrice"]
        if not p_ or not (0 < a.qty < held - 1e-6):
            print(f"ERROR: no open {a.symbol} position larger than {a.qty} shares", file=sys.stderr); return 2
        sold_usd, ret = round(a.qty * p_["entryPrice"], 2), 100 * (a.price / p_["entryPrice"] - 1)
        led["trades"].append({"label": p_["symbol"], "symbol": p_["symbol"], "enteredAt": p_["enteredAt"], "exitedAt": iso(now), "entryPrice": p_["entryPrice"],
                              "exitPrice": a.price, "usd": sold_usd, "rule": p_.get("rule", "dip"), "returnPct": round(ret, 3),
                              "pnlUsd": round(sold_usd * ret / 100, 2), "reason": a.reason, "partial": True})
        p_["usd"] = round(p_["usd"] - sold_usd, 2)
        p_["pctOfAccount"] = round(100 * (held - a.qty) * a.price / a.account_value, 1)
        log("sell", f"sold part of {p_['symbol']} at {a.price} ({ret:+.2f}%, {a.reason}); ${p_['usd']:.2f} of cost still open"); save_led(led, ps); return 0
    if a.cmd == "mark":
        # record each open position's live price for the dashboard's "made today" (prices only)
        f, today = load(a.facts), now.astimezone(CT).date()
        for p_ in ps:
            d = (f.get("symbols") or {}).get(p_["symbol"])
            if not d or not d.get("price"):
                continue
            new_today = ts(p_["enteredAt"]).astimezone(CT).date() == today
            base = p_["entryPrice"] if new_today or not d.get("closes") else float(d["closes"][-1])
            p_["mark"] = {"t": iso(now), "price": float(d["price"]), "dayBase": base, "day": today.isoformat()}
        save_led(led, ps); return 0
    if a.cmd == "log":
        log(a.action, a.detail); save(LEDGER, led); return 0


if __name__ == "__main__":
    sys.exit(main())
