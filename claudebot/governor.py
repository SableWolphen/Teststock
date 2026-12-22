#!/usr/bin/env python3
"""Independent risk governor (board, 2026-11-03): separates "should we trade" from "may we trade".

Every LIVE order must pass `python3 claudebot/governor.py check '<json>'` right before review/place.
The planners decide WHAT to trade; the governor only answers ALLOW or DENY and cannot be argued with:
exit code 0 = allow, 1 = deny (reasons printed). It reads the configs and ledgers itself and also
enforces HARD ceilings written here, so loosening a config file cannot loosen the governor.

Input JSON:
  {"desk": "dip"|"optbuy"|"spread"|"crypto"|"park"|"gap", "side": "buy"|"sell", "symbol": "XLK",
   "usd": 25.0 (buys: dollars to spend; option buys: premium x 100), "quantity": "0.14" (sells),
   "accountNickname": "MCP", "accountValue": 117.2, "buyingPower": 92.1,
   "quoteAgeSec": 12, "now": "2026-11-03T20:14:00Z",
   "gatekeeper": {"pass": true, "live": true}   (option buys: the Profitability Gatekeeper's live verdict)}
Sells that reduce the bot's own positions are allowed even on stale data (exits come first), but only
for shares/contracts the bot's ledger says it bought.

Loss limits (board, 2026-12-11, "Loss limits"): no new buys on any desk once the account is down
LOSS["dailyPct"]% from its value at the first governor check of the day (Chicago date), or for
LOSS["brakeDays"] days after it falls LOSS["drawdownPct"]% below its highest recorded value. After a
brake ends the high mark restarts from the current value, so trading always resumes. Sells, stops and
exits are never blocked. State lives in docs/data/claudebot-risk-state.json; `main` updates it from the
accountValue of each check before deciding.
"""
from __future__ import annotations

import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CT = ZoneInfo("America/Chicago")
HARD = {   # never above these, whatever the configs say (changing them needs the board)
    "account": "MCP", "maxQuoteAgeSec": 180, "accountFloorUsd": 50,
    "dip.maxPctOfAccount": 25, "dip.minPositionUsd": 1, "dip.maxPositionUsdAbs": 5000, "dip.maxOpen": 5,
    "optbuy.maxPremiumUsd": 1000000, "optbuy.maxPctOfAccount": 40, "optbuy.maxOpen": 3, "optbuy.maxTotalPctOfAccount": 40,   # 2026-12-12 options back on: one option at most 40% of the account (about the board's 2026-11-20 "$25, one at a time" on a ~$65 account); was 15% / 30% (board 2026-12-11 "Loss limits"), 100% / 100% before
    "neverSell": ["KO"],
    "park.symbols": ["VOO", "SPY", "IVV"],   # broad S&P 500 funds only
    "crypto.maxPositionUsd": 15, "crypto.symbols": ["BTC", "ETH"],   # board 2026-12-05: daily trend rule, ETH live
    "gap.maxPctOfAccount": 25, "gap.maxOpen": 1,   # board 2026-12-11: gap-down desk, built OFF
    "spread.maxOpen": 1, "spread.widthUsd": 1, "spread.maxLossPctOfAccount": 20,   # board 2026-12-11 "Loss limits": was 80% (2026-11-19)
}
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mktcal  # noqa: E402  shared holiday + early-close calendar
LOSS = {"dailyPct": 5, "drawdownPct": 15, "brakeDays": 5}   # board 2026-12-11 "Loss limits"
STATE_FILE = "docs/data/claudebot-risk-state.json"
HOLIDAYS = mktcal.HOLIDAYS


def load(rel, d=None):
    try:
        with open(os.path.join(ROOT, rel)) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return d


def update_state(state, av, now):
    """Return the new loss-limit state after seeing account value `av` at `now` (pure)."""
    st = dict(state or {})
    if not (isinstance(av, (int, float)) and math.isfinite(av) and av > 0):
        return st
    day = now.astimezone(CT).date().isoformat()
    if st.get("date") != day:
        st["date"], st["dayStartValue"] = day, round(av, 2)
    until = st.get("brakeUntil")
    if until and day >= until:                                    # brake over: restart the high mark here
        st["brakeUntil"], st["peakValue"] = None, round(av, 2)
    st["peakValue"] = round(max(float(st.get("peakValue") or 0), av), 2)
    if not st.get("brakeUntil") and av <= st["peakValue"] * (1 - LOSS["drawdownPct"] / 100):
        st["brakeUntil"] = (now.astimezone(CT).date() + timedelta(days=LOSS["brakeDays"])).isoformat()
        st["brakeReason"] = f"account ${av:.2f} fell {LOSS['drawdownPct']}%+ below its high ${st['peakValue']:.2f} on {day}"
    st["lastValue"], st["updatedAt"] = round(av, 2), now.astimezone(timezone.utc).isoformat()
    return st


def buy_brake(state, av, now):
    """Reasons new buys are blocked by the loss limits right now ([] = none)."""
    st, out = state or {}, []
    day = now.astimezone(CT).date().isoformat()
    if st.get("brakeUntil") and day < st["brakeUntil"]:
        out.append(f"loss brake: no new buys until {st['brakeUntil']} ({st.get('brakeReason', 'big drop from the high')})")
    start = float(st.get("dayStartValue") or 0)
    if st.get("date") == day and start > 0 and math.isfinite(av) and av <= start * (1 - LOSS["dailyPct"] / 100):
        out.append(f"daily loss limit: account ${av:.2f} is {LOSS['dailyPct']}%+ below today's start ${start:.2f}, no new buys until tomorrow")
    return out


def market_open(now):
    return mktcal.market_open(now)   # regular hours, holidays and early closes (12:00 CT)


def check(o, root_loader=load):
    L = root_loader
    deny = []
    now = datetime.fromisoformat((o.get("now") or datetime.now(timezone.utc).isoformat()).replace("Z", "+00:00"))
    desk, side, sym = o.get("desk"), o.get("side"), (o.get("symbol") or "").upper()
    av, bp = float(o.get("accountValue") or 0), float(o.get("buyingPower") or 0)
    usd = float(o.get("usd") or 0)
    quote_age = float(o.get("quoteAgeSec", 1e9))
    if not all(math.isfinite(x) for x in (av, bp, usd, quote_age)) or av < 0 or bp < 0 or quote_age < 0:
        deny.append("invalid or non-finite account, order or quote values")
    if o.get("accountNickname") != HARD["account"]:
        deny.append(f"account must be {HARD['account']}")
    if side not in ("buy", "sell"):
        deny.append("side must be buy or sell")
    if not market_open(now):
        deny.append("market is closed (regular hours only)")
    if side == "sell" and sym in HARD["neverSell"]:
        deny.append(f"{sym} is the board's own holding: the bot never sells it")
    buy = side == "buy"
    if buy:
        # Legacy desks must not bypass the canonical live deployment lock.
        # Keep existing sell checks intact for risk-reducing exits.
        deny.append("Live admission locked: research only; no new exposure")
        if quote_age > HARD["maxQuoteAgeSec"]:
            deny.append(f"quote is stale (> {HARD['maxQuoteAgeSec']}s): no new buys on old data")
        if av < HARD["accountFloorUsd"]:
            deny.append(f"account below the ${HARD['accountFloorUsd']} floor")
        if usd <= 0:
            deny.append("buy amount missing")
        if usd > bp:
            deny.append(f"${usd:.2f} exceeds buying power")
        deny += buy_brake(L(STATE_FILE, {}) or {}, av, now)
    if desk == "dip":
        cfg = L("claudebot/dip_config.json", {}) or {}; r = cfg.get("risk", {})
        led = L("docs/data/claudebot-dip-ledger.json", {}) or {}
        held = led.get("positions") if led.get("positions") is not None else ([led["open"]] if led.get("open") else [])
        if buy:
            allowed = set(cfg.get("symbols") or [])
            for e in (cfg.get("edges") or {}).values():
                if e.get("enabled"):
                    allowed |= set(e.get("symbols") or [])
            if not cfg.get("enabled", True):
                deny.append("Dip desk is disabled")
            if sym not in allowed:
                deny.append(f"{sym} is not on the Dip desk's approved list")
            if any(p.get("symbol") == sym for p in held):
                deny.append(f"already holding {sym}: block duplicate Dip buys")
            cap = max(float(r.get("positionUsd", 25)), av * min(float(r.get("positionPctOfAccount", 20)), HARD["dip.maxPctOfAccount"]) / 100)
            if usd > cap * 1.02 + 0.01:
                deny.append(f"${usd:.2f} is above the position cap ${cap:.2f}")
            if av > 0 and usd > av * HARD["dip.maxPctOfAccount"] / 100 and usd > float(r.get("positionUsd", 25)) * 1.02:
                deny.append(f"above the hard {HARD['dip.maxPctOfAccount']}% of account ceiling")
            if len(held) >= min(int(r.get("maxOpenPositions", 5)), HARD["dip.maxOpen"]):
                deny.append("at the open-position limit")
            if bp - usd < float(r.get("minBuyingPowerAfterUsd", 1)):
                deny.append("would leave too little buying power")
        else:
            mine = [p for p in held if p.get("symbol") == sym]
            if not mine:
                deny.append(f"the Dip ledger holds no {sym}: the bot only sells what it bought")
            else:
                own = sum(float(p.get("usd", 0)) / float(p.get("entryPrice", 1)) for p in mine)
                qty = float(o.get("quantity") or 0)
                if not math.isfinite(qty) or qty <= 0:
                    deny.append("sell quantity must be finite and positive")
                if qty > own * 1.001 + 1e-6:
                    deny.append(f"quantity {o.get('quantity')} is more than the bot bought ({own:.6f})")
    elif desk == "optbuy":
        cfg = L("claudebot/optbuy_config.json", {}) or {}; r = cfg.get("risk", {})
        led = L("docs/data/claudebot-optbuy-ledger.json", {}) or {}
        held = led.get("positions") if led.get("positions") is not None else ([led["open"]] if led.get("open") else [])
        if buy:
            if not cfg.get("enabled"):
                deny.append("options-buying desk is disabled (needs evidence and the board's approval)")
            cap = min(float(r.get("maxPremiumUsd", 50)), HARD["optbuy.maxPremiumUsd"], av * min(float(r.get("maxPctOfAccount", 43)), HARD["optbuy.maxPctOfAccount"]) / 100)
            if usd > cap + 0.01:
                deny.append(f"premium ${usd:.2f} is above the cap ${cap:.2f}")
            if usd > float(o.get("buyingPower", 0)) - 1 + 0.01:
                deny.append(f"premium ${usd:.2f} is more than the free cash (${float(o.get('buyingPower', 0)):.2f} less $1)")
            if len(held) >= min(int(r.get("maxOpenPositions", 1)), HARD["optbuy.maxOpen"]):
                deny.append(f"already holding {len(held)} option(s), the limit")
            tot = sum(p["entryPrice"] * 100 for p in held) + usd
            if tot > av * min(float(r.get("maxTotalPctOfAccount", 43)), HARD["optbuy.maxTotalPctOfAccount"]) / 100 + 0.01:
                deny.append(f"options would total ${tot:.2f}, above the account-wide cap")
            if any(p.get("symbol") == sym for p in held):
                deny.append(f"already holding an option on {sym}")
            gk = o.get("gatekeeper") or {}
            if not (gk.get("pass") and gk.get("live")):
                deny.append("no passing live Profitability Gatekeeper verdict (claudebot/gatekeeper.py, all four questions YES)")
        elif not any(p.get("symbol") == sym or p.get("underlying") == sym or p.get("id") == o.get("optionId") for p in held):
            deny.append("the options ledger holds no such option")
    elif desk == "spread":
        # Board 2026-11-19 ("set all the winnings up"): put credit spreads may trade live. "usd" for an
        # opening order = cash Robinhood holds as collateral (width x 100 - credit x 100) = the max loss.
        cfg = L("claudebot/options_config.json", {}) or {}; r = cfg.get("risk", {}); e_ = cfg.get("entry", {})
        led = L("docs/data/claudebot-options-ledger.json", {}) or {}
        if led.get("mode") != "live":
            deny.append("options ledger is not in live mode")
        if buy:
            if not cfg.get("enabled"):
                deny.append("spread desk is disabled")
            if not (cfg.get("boardApproval") or {}).get("approvalId"):
                deny.append("no recorded board approval for live spreads")
            if sym not in (cfg.get("underlyings") or []):
                deny.append(f"{sym} is not on the spread desk's list")
            if led.get("open") or HARD["spread.maxOpen"] < 1:
                deny.append("a spread is already open (one at a time)")
            if float(e_.get("widthUsd", 9)) > HARD["spread.widthUsd"]:
                deny.append("spread wider than the $1 hard limit")
            if usd > bp - 1 + 0.01:
                deny.append(f"collateral ${usd:.2f} is more than the free cash (${bp:.2f} less $1)")
            if usd > av * min(float(r.get("maxLossPctOfAccount", 80)), HARD["spread.maxLossPctOfAccount"]) / 100 + 0.01:
                deny.append(f"max loss ${usd:.2f} is above {min(float(r.get('maxLossPctOfAccount', 80)), HARD['spread.maxLossPctOfAccount'])}% of the account")
            if now.astimezone(CT).date().isoformat() in (r.get("noNewEntryDates") or {}):
                deny.append("event pause day: no new spreads")
        elif not ((led.get("open") or {}).get("underlying") == sym):
            deny.append("the options ledger holds no spread on that symbol")
    elif desk == "park":
        # Board 2026-11-20 ("make as much money as possible by holding"): idle cash parks in one broad
        # market fund; it is sold only to fund a dip buy. Only the configured fund, only cash on hand.
        pk = ((L("claudebot/dip_config.json", {}) or {}).get("risk") or {}).get("park") or {}
        led = L("docs/data/claudebot-dip-ledger.json", {}) or {}
        if not pk.get("enabled") or sym != pk.get("symbol") or sym not in HARD["park.symbols"]:
            deny.append("not the configured park fund")
        if buy:
            if usd > bp - 1 + 0.01:
                deny.append("park buy must leave $1 in cash")
        elif not ((led.get("park") or {}).get("symbol") == sym):
            deny.append("the ledger holds no parked shares of that fund")
    elif desk == "gap":
        # Board 2026-12-11 ("Build it"): gap-down day-trade desk, OFF until the board approves it live.
        cfg = L("claudebot/gap_config.json", {}) or {}; r = cfg.get("risk", {})
        led = L("docs/data/claudebot-gap-ledger.json", {}) or {}
        pos = led.get("open")
        if buy:
            if not cfg.get("enabled"):
                deny.append("gap desk is disabled")
            if not (cfg.get("boardApproval") or {}).get("approvalId"):
                deny.append("no recorded board approval for the live gap desk")
            if sym not in (cfg.get("symbols") or []):
                deny.append(f"{sym} is not on the gap desk's list")
            if pos or HARD["gap.maxOpen"] < 1:
                deny.append("a gap position is already open (one at a time)")
            pct = min(float(r.get("positionPctOfAccount", 25)), HARD["gap.maxPctOfAccount"])
            if usd > av * pct / 100 + 0.01:
                deny.append(f"${usd:.2f} is above {pct}% of the account")
            if bp - usd < float(r.get("minBuyingPowerAfterUsd", 1)) - 0.01:
                deny.append("would leave too little buying power")
        else:
            qty = float(o.get("quantity") or 0)
            if not pos or (pos.get("symbol") or "").upper() != sym:
                deny.append(f"the gap ledger holds no {sym}: the bot only sells what it bought")
            elif not math.isfinite(qty) or qty <= 0 or qty > float(pos.get("qty", 0)) * 1.001 + 1e-6:
                deny.append("sell quantity must be positive and no more than the gap desk bought")
    elif desk == "crypto":
        ccfg = L("claudebot/config.json", {}) or {}
        t = ccfg.get("trend") or {}
        cled = L("docs/data/claudebot-ledger.json", {}) or {}
        if buy:
            if not (ccfg.get("enabled") and t.get("enabled") and (t.get("boardApproval") or {}).get("approvalId")):
                deny.append("crypto entries are off (only the board-approved daily trend rule may buy)")
            if sym not in (t.get("symbols") or []) or sym not in HARD["crypto.symbols"]:
                deny.append(f"{sym} is not on the crypto trend desk's approved list")
            cap = min(float(t.get("maxPositionUsd", 0)), float((ccfg.get("risk") or {}).get("maxPositionUsd", 0)), HARD["crypto.maxPositionUsd"])
            if usd > cap + 0.01:
                deny.append(f"${usd:.2f} is above the crypto cap ${cap:.2f}")
            if cled.get("open"):
                deny.append("a crypto position is already open (one at a time)")
        elif not cled.get("open") or (cled["open"].get("symbol") or "").upper() != sym:
            deny.append("the crypto ledger holds nothing to sell in that coin")
    else:
        deny.append(f"unknown desk {desk!r}")
    return {"allow": not deny, "reasons": deny or ["all checks passed"], "desk": desk, "side": side, "symbol": sym}


def main():
    if len(sys.argv) < 3 or sys.argv[1] != "check":
        print("usage: governor.py check '<json>'"); sys.exit(2)
    o = json.loads(sys.argv[2])
    try:   # record today's start value and the high mark before deciding (never blocks a check)
        now = datetime.fromisoformat((o.get("now") or datetime.now(timezone.utc).isoformat()).replace("Z", "+00:00"))
        if o.get("accountNickname") == HARD["account"]:
            path = os.path.join(ROOT, STATE_FILE)
            new = update_state(load(STATE_FILE, {}) or {}, float(o.get("accountValue") or 0), now)
            with open(path + ".tmp", "w") as f:
                json.dump(new, f, indent=1)
            os.replace(path + ".tmp", path)
    except Exception as e:  # noqa: BLE001
        print(f"warning: risk state not updated: {e}", file=sys.stderr)
    res = check(o)
    print(json.dumps(res))
    sys.exit(0 if res["allow"] else 1)


if __name__ == "__main__":
    main()
