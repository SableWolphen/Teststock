#!/usr/bin/env python3
"""Day-trade PAPER desk, GitHub edition (free, after each close; no Claude usage, no orders).
Fetches 5-minute bars and the prior close from Alpaca and replays each finished trading day through
daytrade_paper.py (same strategies, same $25 pretend trades). Idempotent per day.

GitHub often starts the after-close run hours late, after midnight New York time. Replaying only
"today" then found no bars and silently skipped the day, so the desk missed sessions. It now replays
every finished session since the last recorded one (up to the last 7 calendar days), plus any
recorded day that a newly added strategy has not replayed yet."""
import importlib.util, json, os, sys, urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
HERE = os.path.dirname(os.path.abspath(__file__))
sp = importlib.util.spec_from_file_location("dp", os.path.join(HERE, "daytrade_paper.py")); dp = importlib.util.module_from_spec(sp); sp.loader.exec_module(dp)
SYMS = ["SPY", "QQQ", "DIA", "IWM", "SMH", "XLK", "KRE", "VOO"]
LOOKBACK_DAYS = 7


def missing_sessions(session_days, recorded, today):
    """Trading days to replay, oldest first: sessions after the newest recorded day, up to today."""
    last = max(recorded) if recorded else ""
    return sorted(d for d in set(session_days) if last < d <= today and d not in recorded)


def holes(session_days, recorded):
    """Sessions between the first and last recorded day that were never replayed (late runs before the
    2026-12-11 fix skipped Nov 4, Nov 23, Nov 27, Nov 30, Dec 1 and Dec 2)."""
    if not recorded:
        return []
    lo, hi = min(recorded), max(recorded)
    return sorted(d for d in set(session_days) if lo < d < hi and d not in recorded)


def day_input(day, daily, fetch):
    """Build daytrade_paper input for one day from daily bars {sym: [bars]} and a 5-minute fetcher."""
    inp = {"date": day, "prevClose": {}, "symbols": {}}
    for s, d in daily.items():
        prev = [b for b in d if b["t"][:10] < day]
        try:
            b5 = fetch(s, day)
        except Exception as e:  # noqa: BLE001
            print(s, day, "failed", e, file=sys.stderr); continue
        if prev and b5:
            inp["symbols"][s] = {"prevClose": prev[-1]["c"], "bars": [{"t": b["t"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"], "v": b["v"]} for b in b5]}
    return inp


def main():
    H = {"APCA-API-KEY-ID": os.environ["ALPACA_API_KEY"], "APCA-API-SECRET-KEY": os.environ["ALPACA_API_SECRET"], "User-Agent": "teststock"}
    get = lambda u: json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=60).read())
    today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    led = dp.load(dp.LEDGER) or {"schemaVersion": 1, "mode": "paper", "positionUsd": dp.POSITION_USD, "days": [], "strategies": {}, "runs": []}
    # 2026-12-12: a strategy added after days were recorded (gaplive, 2026-12-11) replays those days too,
    # so its record covers the same sessions as the others instead of starting from zero.
    backfill = [d for d in led.get("days", []) if dp.missing_strategies(led, d)]
    first = min([(datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)).date().isoformat()] + backfill + led.get("days", [])[:1])
    start = (datetime.fromisoformat(first) - timedelta(days=7)).date().isoformat()
    daily = {}
    for s in SYMS:
        try:
            daily[s] = get(f"https://data.alpaca.markets/v2/stocks/{s}/bars?timeframe=1Day&start={start}&adjustment=split&feed=iex&limit=200")["bars"] or []
        except Exception as e:  # noqa: BLE001
            print(s, "daily failed", e, file=sys.stderr)
    fetch = lambda s, day: get(f"https://data.alpaca.markets/v2/stocks/{s}/bars?timeframe=5Min&start={day}T13:00:00Z&end={day}T21:00:00Z&adjustment=split&feed=iex&limit=1000")["bars"] or []
    cutoff = (datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=LOOKBACK_DAYS)).isoformat()
    sessions = {b["t"][:10] for bars in daily.values() for b in bars if b["t"][:10] >= cutoff} | {today}
    all_sessions = {b["t"][:10] for bars in daily.values() for b in bars}
    todo = sorted(set(backfill) | set(missing_sessions(sessions, led.get("days", []), today)) | set(holes(all_sessions, led.get("days", []))))
    # A replay may finish before VOO's final bar is available.
    forward = led.get("forwardGap", {}).get("sessions", [])
    if today not in todo and (not forward or forward[-1]["date"] < today):
        todo.append(today)
    if not todo:
        print("nothing new to replay"); return 0
    wrote = False
    for day in todo:
        inp = day_input(day, daily, fetch)
        if not inp["symbols"]:
            print(day, "no bars (holiday, weekend or not open yet)"); continue
        out = dp.run(inp, led)
        print(day, out)
        wrote = wrote or out["status"] == "ok"
    if wrote:
        with open(dp.LEDGER, "w") as f:
            json.dump(led, f, indent=1); f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
