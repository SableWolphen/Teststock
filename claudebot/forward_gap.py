"""Frozen after-close ETF gap replay. Paper evidence only; no broker dependencies."""
from __future__ import annotations

from datetime import datetime
from math import isfinite
from zoneinfo import ZoneInfo

from mktcal import close_minute, is_trading_day

ET = ZoneInfo("America/New_York")
SYMBOLS = ("SPY", "QQQ", "DIA", "IWM", "SMH", "XLK", "KRE")
FIRST_SESSION = "2026-12-03"
RULES = {
    "version": "gap-v1",
    "firstSession": FIRST_SESSION,
    "universe": list(SYMBOLS),
    "startingCashUsd": 100,
    "slotUsd": 25,
    "gapPct": 1,
    "stopPct": 1,
    "baseCostBpsPerSide": 10,
    "stressCostBpsPerSide": 20,
    "fillModel": "5-minute bars; next opening print; stop wins ties; adverse stop gaps; base 5bps half-spread + 5bps slippage per side",
    "benchmark": "VOO price return from the first accepted session's open, net of modeled round trip; uninvested cash earns zero",
    "drawdown": "Peak-to-trough at session closes, not intraday",
    "coverage": "All seven ETF opening prints and previous closes, each candidate through its exit, and VOO open/close required",
    "status": "Paper only. No broker orders or live admission.",
}
OPEN = 570


def _minute(bar):
    stamp = bar["t"].astimezone(ET)
    return stamp.hour * 60 + stamp.minute


def _valid_bar(bar):
    o, h, low, c, vol = (bar[k] for k in ("o", "h", "l", "c", "v"))
    return all(isfinite(x) for x in (o, h, low, c, vol)) and 0 < low <= min(o, c) <= max(o, c) <= h and vol > 0


def _regular(bars, minute_end, date):
    for b in bars:
        stamp = b["t"]
        if (stamp.tzinfo is None or stamp.astimezone(ET).date().isoformat() != date
                or stamp.minute % 5 or stamp.second or stamp.microsecond):
            return {}
    regular = [b for b in bars if OPEN <= _minute(b) < minute_end]
    return {_minute(b): b for b in regular if _valid_bar(b)} if len({_minute(b) for b in regular}) == len(regular) else {}


def _returns(entry, exit_, bps):
    cost = bps / 10000
    return exit_ * (1 - cost) / (entry * (1 + cost)) - 1


def _trade(bars, previous, exit_min):
    if bars[OPEN]["o"] > previous * (1 - RULES["gapPct"] / 100):
        return None
    entry = bars[OPEN + 5]["o"]
    if entry >= previous:
        return None
    stop = entry * (1 - RULES["stopPct"] / 100)
    for minute in range(OPEN + 5, exit_min, 5):
        b = bars[minute]
        if b["l"] <= stop:
            return entry, min(stop, b["o"]), "stop"
        if minute > OPEN + 5 and b["h"] >= previous:
            return entry, max(previous, b["o"]), "gap filled"
    return entry, bars[exit_min]["o"], "session cutoff"


def _drawdown(equities):
    top = RULES["startingCashUsd"]
    worst = 0
    for e in equities:
        top = max(top, e)
        worst = max(worst, (top - e) / top * 100)
    return round(worst, 3)


def _summary(sessions):
    initial = RULES["startingCashUsd"]
    latest = sessions[-1]
    trades = [t for session in sessions for t in session["trades"]]
    win = sum(t["netPnlUsd"] for t in trades if t["netPnlUsd"] > 0)
    loss = -sum(t["netPnlUsd"] for t in trades if t["netPnlUsd"] < 0)
    daily = [s["equityUsd"] for s in sessions]
    voo_daily = [s["vooEquityUsd"] for s in sessions]
    return {
        "sessions": len(sessions), "trades": len(trades),
        "netPnlUsd": round(latest["equityUsd"] - initial, 4),
        "stressNetPnlUsd": round(latest["stressEquityUsd"] - initial, 4),
        "cashPnlUsd": 0,
        "vooPnlUsd": round(latest["vooEquityUsd"] - initial, 4),
        "maxDrawdownPct": _drawdown(daily),
        "vooMaxDrawdownPct": _drawdown(voo_daily),
        "profitFactor": round(win / loss, 3) if loss else None,
    }


def record(ledger, date, symbols, now: datetime):
    """Record the current, completed session only; never backfill old bars."""
    et = now.astimezone(ET)
    if date < FIRST_SESSION or date != et.date().isoformat() or not is_trading_day(date):
        return False
    close = close_minute(date) + 60
    if et.hour * 60 + et.minute < close:
        return False
    report = ledger.get("forwardGap")
    if report is not None and (report.get("source") != "FORWARD_PAPER_ONLY" or report.get("rules") != RULES):
        raise ValueError("Forward gap ledger is incompatible with the frozen experiment")
    sessions = report["sessions"] if report else []
    if sessions and date <= sessions[-1]["date"]:
        return False
    exit_min = close - 20
    regular = {s: _regular(symbols.get(s, {}).get("bars", []), close, date) for s in (*SYMBOLS, "VOO")}
    voo = regular["VOO"]
    if OPEN not in voo or close - 5 not in voo:
        return False
    games = []
    for sym in SYMBOLS:
        bars, prev = regular[sym], symbols.get(sym, {}).get("prevClose")
        if not isinstance(prev, (int, float)) or not isfinite(prev) or prev <= 0 or OPEN not in bars:
            return False
        try:
            result = _trade(bars, prev, exit_min)
        except KeyError:  # Missing bar while there was still a candidate or open position.
            return False
        if result:
            games.append((sym, result))
    initial = RULES["startingCashUsd"]
    equity = sessions[-1]["equityUsd"] if sessions else initial
    stress_equity = sessions[-1]["stressEquityUsd"] if sessions else initial
    # No intraday recycling: allocate from beginning-of-session cash in a fixed order.
    remaining = max(0, min(equity, stress_equity))
    trades = []
    for symbol, (entry, exit_, reason) in games:
        usd = min(RULES["slotUsd"], remaining)
        if usd < 1:
            break
        remaining -= usd
        trades.append({
            "symbol": symbol, "allocatedUsd": round(usd, 6),
            "netPnlUsd": round(usd * _returns(entry, exit_, RULES["baseCostBpsPerSide"]), 6),
            "stressPnlUsd": round(usd * _returns(entry, exit_, RULES["stressCostBpsPerSide"]), 6),
            "entry": entry, "exit": exit_, "reason": reason,
        })
    voo_open = sessions[0]["vooOpen"] if sessions else voo[OPEN]["o"]
    new = sessions + [{
        "date": date, "trades": trades, "vooOpen": voo_open, "vooClose": voo[close - 5]["c"],
        "equityUsd": round(equity + sum(t["netPnlUsd"] for t in trades), 6),
        "stressEquityUsd": round(stress_equity + sum(t["stressPnlUsd"] for t in trades), 6),
        "vooEquityUsd": round(initial * (1 + _returns(voo_open, voo[close - 5]["c"], RULES["baseCostBpsPerSide"])), 6),
    }]
    ledger["forwardGap"] = {
        "source": "FORWARD_PAPER_ONLY", "rules": RULES,
        "updatedAt": now.isoformat().replace("+00:00", "Z"),
        "summary": _summary(new), "sessions": new,
    }
    return True

