"""Series-wide spend ceiling (Notes 08-10) over the one persistent Note 08 ledger.

Why this lives outside src/n08: every file in src/n08, tests/ and tools/ is hashed into the Note 08 freezes
(n08.freeze.frozen_paths globs those directories), so a new or edited file there would break
`python3 -m n08.freeze verify voi-v1`. The frozen n08.ledger.SpendLedger refuses any cap other than the
ledger's genesis cap ($25), which is correct for the frozen studies. Later notes use SeriesLedger instead:
  - the same ledger file and the same reserve/settle record format, so the frozen code can still replay it;
  - the ceiling from budget/SERIES-BUDGET.json, not the genesis cap;
  - one more check: every stage must belong to exactly one allocation, and the allocation's cap must hold.
Historical records are never edited; nothing is written by `status`.

    python3 budget/series_budget.py status       # read-only summary
"""
import json
import sys
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from n08.ledger import CapExceeded, LedgerError, SpendLedger, _now  # noqa: E402  (frozen; imported, never edited)

CONFIG_PATH = ROOT / "budget" / "SERIES-BUDGET.json"
TOL = 1e-6


def load_config(path=CONFIG_PATH):
    cfg = json.loads(Path(path).read_text())
    check_config(cfg)
    return cfg


def _f(x):
    return Fraction(str(x))


def check_config(cfg):
    """Structural checks. Raises LedgerError on any inconsistency."""
    hist = cfg["ceiling_history"]
    if float(hist[0]["ceiling_usd"]) != float(cfg["ledger"]["genesis_cap_usd"]):
        raise LedgerError("first ceiling in the history must equal the ledger genesis cap")
    if float(hist[-1]["ceiling_usd"]) != float(cfg["ceiling_usd"]):
        raise LedgerError("ceiling_usd must equal the latest ceiling_history entry")
    if any(float(b["ceiling_usd"]) < float(a["ceiling_usd"]) for a, b in zip(hist, hist[1:])):
        raise LedgerError("the ceiling history must not decrease")
    total = sum(_f(a["cap_usd"]) for a in cfg["allocations"].values())
    if abs(total - _f(cfg["ceiling_usd"])) > _f(TOL):
        raise LedgerError(f"allocations sum to {float(total)}, not the ceiling {cfg['ceiling_usd']}")
    seen = {}
    for name, a in cfg["allocations"].items():
        for s in a["stages"]:
            if s in seen:
                raise LedgerError(f"stage {s!r} is in two allocations ({seen[s]}, {name})")
            seen[s] = name
    return True


def stage_allocation(cfg):
    return {s: name for name, a in cfg["allocations"].items() for s in a["stages"]}


def read_records(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def status(cfg=None, ledger_path=None):
    """Read-only summary of the series budget against the ledger."""
    cfg = cfg or load_config()
    path = Path(ledger_path or ROOT / cfg["ledger"]["path"])
    recs = read_records(path)
    gen = recs[0]
    if gen.get("type") != "genesis" or gen.get("experiment") != cfg["ledger"]["experiment_id"]:
        raise LedgerError("ledger does not start with the expected genesis record")
    stages = sorted({r["stage"] for r in recs if r["type"] == "reserve"})
    by_stage = {s: SpendLedger._committed(recs, s) for s in stages}
    s2a = stage_allocation(cfg)
    unmapped = [s for s in stages if s not in s2a]
    allocs = {}
    for name, a in cfg["allocations"].items():
        spent = sum(by_stage.get(s, 0.0) for s in a["stages"])
        allocs[name] = {"cap_usd": a["cap_usd"], "status": a["status"], "committed_usd": round(spent, 6),
                        "remaining_usd": round(a["cap_usd"] - spent, 6)}
    committed = SpendLedger._committed(recs)
    return {"ceiling_usd": cfg["ceiling_usd"], "committed_usd": round(committed, 6),
            "remaining_usd": round(cfg["ceiling_usd"] - committed, 6),
            "allocations": allocs, "by_stage_usd": {s: round(v, 6) for s, v in by_stage.items()},
            "unmapped_stages": unmapped, "ledger_records": len(recs),
            "unsettled": sum(r["type"] == "reserve" for r in recs) - sum(r["type"] == "settle" for r in recs),
            "ok": not unmapped and committed <= cfg["ceiling_usd"] + 1e-12
                  and all(v["remaining_usd"] >= -TOL for v in allocs.values())}


class SeriesLedger(SpendLedger):
    """SpendLedger with the series ceiling and per-allocation caps. Same file, same record format.

    It never creates a ledger: the series ledger must already exist (it must never be reset)."""

    def __init__(self, allocation, cfg=None, path=None, usd_per_m_input=4.0, usd_per_m_output=20.0):
        self.cfg = cfg or load_config()
        check_config(self.cfg)
        if allocation not in self.cfg["allocations"]:
            raise LedgerError(f"unknown allocation {allocation!r}")
        self.allocation = allocation
        self.path = Path(path or ROOT / self.cfg["ledger"]["path"])
        if not self.path.is_file():
            raise LedgerError("series ledger is missing: it must never be reset or recreated")
        self.cap = float(self.cfg["ceiling_usd"])
        self.pin, self.pout = usd_per_m_input, usd_per_m_output
        gen = self.records()[0]
        if gen.get("type") != "genesis" or gen.get("experiment") != self.cfg["ledger"]["experiment_id"]:
            raise LedgerError("ledger does not start with the series genesis record")
        if float(gen["global_cap_usd"]) != float(self.cfg["ledger"]["genesis_cap_usd"]):
            raise LedgerError("ledger genesis cap differs from the configured genesis cap")
        if (gen["usd_per_m_input"], gen["usd_per_m_output"]) != (self.pin, self.pout):
            raise LedgerError("pricing differs from the ledger genesis pricing")

    def reserve(self, stage, stage_cap_usd, run_id, worst_usd, meta=None):
        a = self.cfg["allocations"][self.allocation]
        if stage not in a["stages"]:
            raise LedgerError(f"stage {stage!r} is not registered under allocation {self.allocation!r}")
        if a["status"] == "closed":
            raise LedgerError(f"allocation {self.allocation!r} is closed")
        with self._locked("a+") as f:
            f.seek(0)
            recs = [json.loads(line) for line in f if line.strip()]
            g = self._committed(recs)
            s = self._committed(recs, stage)
            al = sum(self._committed(recs, st) for st in a["stages"])
            if g + worst_usd > self.cap + 1e-12:
                raise CapExceeded(f"series ceiling: committed ${g:.4f} + worst case ${worst_usd:.4f} > ${self.cap:.2f}")
            if al + worst_usd > float(a["cap_usd"]) + 1e-12:
                raise CapExceeded(f"{self.allocation} allocation: committed ${al:.4f} + worst case ${worst_usd:.4f} "
                                  f"> ${float(a['cap_usd']):.2f}")
            if s + worst_usd > stage_cap_usd + 1e-12:
                raise CapExceeded(f"{stage} sub-cap: committed ${s:.4f} + worst case ${worst_usd:.4f} > ${stage_cap_usd:.2f}")
            rid = f"{run_id}:{sum(r['type'] == 'reserve' for r in recs) + 1}"
            self._append(f, {"type": "reserve", "reservation_id": rid, "stage": stage, "run_id": run_id,
                             "worst_case_usd": worst_usd, "stage_cap_usd": stage_cap_usd,
                             "allocation": self.allocation, "series_ceiling_usd": self.cap, "at": _now(),
                             **(meta or {})})
        return rid


if __name__ == "__main__":
    if sys.argv[1:] != ["status"]:
        sys.exit("usage: python3 budget/series_budget.py status")
    print(json.dumps(status(), indent=1))
