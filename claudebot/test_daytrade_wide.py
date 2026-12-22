"""Market-wide lab catch-up (CEO 2026-12-13). Run: python claudebot/test_daytrade_wide.py
GitHub runs the after-close slot the next morning; the lab must still record the finished sessions it missed."""
import importlib.util, os, json, tempfile
from datetime import datetime, timezone
spec = importlib.util.spec_from_file_location("dw", os.path.join(os.path.dirname(os.path.abspath(__file__)), "daytrade_wide.py"))
dw = importlib.util.module_from_spec(spec); spec.loader.exec_module(dw)
U = lambda s: datetime.fromisoformat(s).replace(tzinfo=timezone.utc)
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import mktcal
from datetime import date, timedelta
D = [(date(2026, 11, 10) + timedelta(days=i)).isoformat() for i in range(25) if mktcal.is_trading_day(date(2026, 11, 10) + timedelta(days=i))]   # 11-10 .. 12-04
# Tuesday 2026-12-08 07:11 UTC (the late "after close" run): Monday 12-07 is finished, Tuesday has not opened
assert dw.pending_days({"days": D}, U("2026-12-08T07:11:00")) == ["2026-12-07"], dw.pending_days({"days": D}, U("2026-12-08T07:11:00"))
# Saturday morning: the whole missed week, oldest first, capped at 5 per run
assert dw.pending_days({"days": D}, U("2026-12-12T12:30:00")) == ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"]
assert dw.pending_days({"days": D + ["2026-12-07", "2026-12-08"]}, U("2026-12-12T12:30:00"), max_days=2) == ["2026-12-09", "2026-12-10"]
# same day: before the close (+15 min) today is not offered, after it is
assert "2026-12-10" not in dw.pending_days({"days": D + ["2026-12-07", "2026-12-08", "2026-12-09"]}, U("2026-12-10T20:30:00"))
assert dw.pending_days({"days": D + ["2026-12-07", "2026-12-08", "2026-12-09"]}, U("2026-12-10T21:25:00")) == ["2026-12-10"]
# holidays and weekends never; early close (2026-11-27 ends 12:00 CT) is offered after 12:15 CT
assert "2026-11-26" not in dw.pending_days({"days": []}, U("2026-11-30T12:00:00"), max_days=99)
assert "2026-11-28" not in dw.pending_days({"days": []}, U("2026-11-30T12:00:00"), max_days=99)
B = [x for x in D if x <= "2026-11-25"]
assert dw.pending_days({"days": B}, U("2026-11-27T18:20:00")) == ["2026-11-27"]
assert dw.pending_days({"days": B}, U("2026-11-27T18:00:00")) == []
# a gap from earlier in the two-week window is caught up too
assert dw.pending_days({"days": [x for x in D if x != "2026-12-01"]}, U("2026-12-05T04:46:00")) == ["2026-12-01"]
# nothing left: main exits cleanly without fetching or writing
with tempfile.TemporaryDirectory() as d:
    o_out, o_fetch = dw.OUT, dw.fetch
    dw.OUT = d + "/w.json"
    json.dump({"days": D, "strategies": {}, "pairs": {}, "runs": []}, open(dw.OUT, "w"))
    calls = []
    dw.fetch = lambda day: calls.append(day) or {"date": day, "symbols": {}}
    assert dw.main([]) == 0 and calls                              # fetches missed days; too few stocks -> "wait", file untouched
    assert json.load(open(dw.OUT))["days"] == D
    dw.OUT, dw.fetch = o_out, o_fetch
print("market-wide lab catch-up ok")
