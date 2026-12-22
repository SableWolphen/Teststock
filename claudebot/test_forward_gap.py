"""Read-only forward-gap scenarios; fixtures require neither broker nor network."""
from copy import deepcopy
from datetime import datetime, timedelta
import unittest

from forward_gap import ET, SYMBOLS, record
from daytrade_paper import run


def session(day=3, *, early=False):
    start = datetime(2026, 12, day, 9, 30, tzinfo=ET)
    count = 42 if early else 78
    return {
        s: {
            "prevClose": 101.5,
            "bars": [
                {"t": start + i * timedelta(minutes=5), "o": 100., "h": 100.1,
                 "l": 99.9, "c": 100., "v": 100.}
                for i in range(count)
            ],
        }
        for s in (*SYMBOLS, "VOO")
    }


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=ET)


class ForwardGap(unittest.TestCase):
    def test_no_backfill_future_or_incomplete_session(self):
        ledger = {}
        self.assertFalse(record(ledger, "2026-12-02", session(2), at(2, 17)))
        self.assertFalse(record(ledger, "2026-12-03", session(), at(4, 17)))
        self.assertFalse(record(ledger, "2026-12-03", session(), at(3, 15, 59)))
        missing = session()
        missing["IWM"]["bars"].pop(4)
        self.assertFalse(record(ledger, "2026-12-03", missing, at(3, 16)))
        self.assertNotIn("forwardGap", ledger)

    def test_cash_cap_cost_benchmark_and_idempotence(self):
        ledger = {"strategies": {"gap": {"trades": [{"day": "2026-11-15"}]}}}
        fixture = session()
        fixture["VOO"]["bars"][-1].update(c=102., h=102.)
        self.assertTrue(record(ledger, "2026-12-03", fixture, at(3, 16)))
        self.assertFalse(record(ledger, "2026-12-03", fixture, at(3, 17)))
        report = ledger["forwardGap"]
        self.assertEqual(report["source"], "FORWARD_PAPER_ONLY")
        self.assertEqual(report["summary"]["sessions"], 1)
        self.assertEqual(report["summary"]["trades"], 4)
        self.assertEqual(sum(t["allocatedUsd"] for t in report["sessions"][0]["trades"]), 100)
        self.assertAlmostEqual(report["summary"]["netPnlUsd"], -.1998, places=4)
        self.assertLess(report["summary"]["stressNetPnlUsd"], report["summary"]["netPnlUsd"])
        self.assertEqual(report["summary"]["cashPnlUsd"], 0)
        self.assertAlmostEqual(report["summary"]["vooPnlUsd"], 1.7962, places=4)
        self.assertAlmostEqual(report["summary"]["maxDrawdownPct"], .2, places=3)

    def test_stop_wins_intrabar_tie_and_open_gap_is_adverse(self):
        ledger = {}
        fixture = session()
        fixture["SPY"]["bars"][2].update(o=97., l=96., h=103.)
        self.assertTrue(record(ledger, "2026-12-03", fixture, at(3, 17)))
        trade = ledger["forwardGap"]["sessions"][0]["trades"][0]
        self.assertEqual((trade["reason"], trade["exit"]), ("stop", 97.))

    def test_early_close_fourth_slot_respects_cash_and_no_signal_day(self):
        ledger = {}
        first = session()
        self.assertTrue(record(ledger, "2026-12-03", first, at(3, 17)))
        next_day = session(24, early=True)
        self.assertTrue(record(ledger, "2026-12-24", next_day, at(24, 13)))
        report = ledger["forwardGap"]
        prev, next_ = report["sessions"]
        self.assertEqual(len(next_["trades"]), 4)
        self.assertLessEqual(sum(t["allocatedUsd"] for t in next_["trades"]), prev["stressEquityUsd"] + 1e-6)
        self.assertLess(next_["trades"][-1]["allocatedUsd"], 25)
        no_signal = session(28)
        for symbol in SYMBOLS:
            no_signal[symbol]["prevClose"] = 100.
        self.assertTrue(record(ledger, "2026-12-28", no_signal, at(28, 16, 20)))
        self.assertEqual(ledger["forwardGap"]["sessions"][-1]["trades"], [])
        self.assertEqual(ledger["forwardGap"]["summary"]["sessions"], 3)

    def test_paper_entry_point_can_recover_benchmark_for_already_replayed_day(self):
        ledger = {"days": ["2026-12-03"], "strategies": {}}
        symbols = session()
        for data in symbols.values():
            for bar in data["bars"]:
                bar["t"] = bar["t"].isoformat()
        payload = {"date": "2026-12-03", "symbols": symbols}
        self.assertEqual(run(payload, ledger, now=at(3, 17))["status"], "ok")
        self.assertEqual(ledger["days"], ["2026-12-03"])
        self.assertEqual(ledger["forwardGap"]["summary"]["sessions"], 1)
        self.assertEqual(run(payload, ledger, now=at(3, 17))["status"], "skip")

    def test_previous_day_bars_cannot_count_as_forward(self):
        self.assertFalse(record({}, "2026-12-04", session(3), at(4, 17)))

    def test_wrong_version_does_not_contaminate_existing_experiment(self):
        ledger = {}
        self.assertTrue(record(ledger, "2026-12-03", session(), at(3, 17)))
        corrupt = deepcopy(ledger)
        corrupt["forwardGap"]["rules"]["gapPct"] = 2
        with self.assertRaises(ValueError):
            record(corrupt, "2026-12-04", session(4), at(4, 17))
        self.assertEqual(len(corrupt["forwardGap"]["sessions"]), 1)


if __name__ == "__main__":
    unittest.main()

