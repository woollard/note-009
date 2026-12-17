"""Offline tests for the series budget (no network, never touches the real ledger except to read it).

    python3 -m unittest budget/test_series_budget.py
"""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import series_budget as sb  # noqa: E402
from n08.ledger import CapExceeded, LedgerError, SpendLedger  # noqa: E402

REAL_LEDGER = sb.ROOT / "ledger" / "spend_ledger.jsonl"


def _cfg(**alloc_updates):
    cfg = json.loads(sb.CONFIG_PATH.read_text())
    for name, upd in alloc_updates.items():
        cfg["allocations"][name].update(upd)
    return cfg


class TempLedger:
    """A synthetic ledger with the real genesis format and some historical spend."""

    def __init__(self, historical_usd=18.041076, stage="voi-v1"):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "spend_ledger.jsonl"
        recs = [{"type": "genesis", "experiment": "note08-four-nights", "global_cap_usd": 25.0,
                 "usd_per_m_input": 4.0, "usd_per_m_output": 20.0, "at": "2026-11-22T00:00:00+00:00"},
                {"type": "reserve", "reservation_id": "hist:1", "stage": stage, "run_id": "hist",
                 "worst_case_usd": 0.4, "stage_cap_usd": 25.0, "at": "2026-11-22T00:00:01+00:00"},
                {"type": "settle", "reservation_id": "hist:1", "usd": historical_usd, "basis": "usage",
                 "at": "2026-11-22T00:00:02+00:00"}]
        self.path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in recs))

    def cleanup(self):
        shutil.rmtree(self.dir)


class ConfigTests(unittest.TestCase):
    def test_real_config_is_consistent(self):
        cfg = sb.load_config()
        self.assertEqual(cfg["ceiling_usd"], 40.0)
        self.assertEqual(cfg["ceiling_history"][0]["ceiling_usd"], 25.0)
        self.assertEqual(cfg["allocations"]["note09"]["cap_usd"], 10.0)
        self.assertEqual(cfg["allocations"]["note10"]["cap_usd"], 7.0)
        self.assertAlmostEqual(cfg["allocations"]["reserve"]["cap_usd"], 4.958924, places=6)

    def test_allocations_must_sum_to_ceiling(self):
        bad = _cfg(note09={"cap_usd": 11.0})
        with self.assertRaises(LedgerError):
            sb.check_config(bad)

    def test_stage_in_two_allocations_rejected(self):
        bad = _cfg(note09={"stages": ["voi-v1"]})
        with self.assertRaises(LedgerError):
            sb.check_config(bad)

    def test_ceiling_history_cannot_decrease(self):
        bad = _cfg()
        bad["ceiling_history"].append({"effective": "x", "ceiling_usd": 30.0})
        bad["ceiling_usd"] = 30.0
        with self.assertRaises(LedgerError):
            sb.check_config(bad)


@unittest.skipUnless(REAL_LEDGER.is_file(), "real ledger not present")
class RealLedgerReadOnly(unittest.TestCase):
    def test_status_matches_frozen_ledger_and_writes_nothing(self):
        before = REAL_LEDGER.read_bytes()
        st = sb.status()
        self.assertEqual(REAL_LEDGER.read_bytes(), before)
        self.assertTrue(st["ok"], st)
        self.assertEqual(st["unmapped_stages"], [])
        frozen = SpendLedger(REAL_LEDGER, 25.0).summary()  # frozen class, frozen cap: still accepted
        self.assertAlmostEqual(st["committed_usd"], frozen["committed_usd"], places=6)
        self.assertAlmostEqual(st["allocations"]["note08"]["remaining_usd"], 0.0, places=6)


class SeriesLedgerTests(unittest.TestCase):
    def setUp(self):
        self.t = TempLedger()
        self.cfg = _cfg(note09={"stages": ["n09-test"]})
        self.prefix = self.t.path.read_bytes()

    def tearDown(self):
        self.t.cleanup()

    def test_reserve_within_allocation_and_history_preserved(self):
        led = sb.SeriesLedger("note09", cfg=self.cfg, path=self.t.path)
        rid = led.reserve("n09-test", 10.0, "run", 0.4)
        led.settle(rid, usage={"input_tokens": 1000, "output_tokens": 1000})
        data = self.t.path.read_bytes()
        self.assertTrue(data.startswith(self.prefix))  # historical records byte-identical
        st = sb.status(cfg=self.cfg, ledger_path=self.t.path)
        self.assertAlmostEqual(st["allocations"]["note09"]["committed_usd"], 0.024, places=6)
        # the frozen class can still replay the ledger after series records are appended
        SpendLedger(self.t.path, 25.0).summary()

    def test_allocation_cap_binds(self):
        led = sb.SeriesLedger("note09", cfg=self.cfg, path=self.t.path)
        for i in range(24):
            led.reserve("n09-test", 10.0, "run", 0.4)  # 24 x 0.4 = 9.6 unsettled worst cases
        with self.assertRaises(CapExceeded):
            led.reserve("n09-test", 10.0, "run", 0.41)

    def test_series_ceiling_binds(self):
        t = TempLedger(historical_usd=39.8)
        try:
            led = sb.SeriesLedger("note09", cfg=self.cfg, path=t.path)
            with self.assertRaises(CapExceeded) as e:
                led.reserve("n09-test", 10.0, "run", 0.4)
            self.assertIn("series ceiling", str(e.exception))
        finally:
            t.cleanup()

    def test_unregistered_stage_and_closed_allocation_refused(self):
        led = sb.SeriesLedger("note09", cfg=self.cfg, path=self.t.path)
        with self.assertRaises(LedgerError):
            led.reserve("other-stage", 10.0, "run", 0.1)
        with self.assertRaises(LedgerError):
            sb.SeriesLedger("note08", cfg=self.cfg, path=self.t.path).reserve("voi-v1", 25.0, "run", 0.1)
        self.assertEqual(self.t.path.read_bytes(), self.prefix)

    def test_missing_ledger_is_never_created(self):
        missing = self.t.dir / "absent.jsonl"
        with self.assertRaises(LedgerError):
            sb.SeriesLedger("note09", cfg=self.cfg, path=missing)
        self.assertFalse(missing.exists())

    def test_unmapped_stage_flags_status(self):
        cfg = copy.deepcopy(self.cfg)
        cfg["allocations"]["note08"]["stages"] = []
        cfg["allocations"]["note08"]["cap_usd"] = 18.041076
        st = sb.status(cfg=cfg, ledger_path=self.t.path)
        self.assertEqual(st["unmapped_stages"], ["voi-v1"])
        self.assertFalse(st["ok"])


if __name__ == "__main__":
    unittest.main()
