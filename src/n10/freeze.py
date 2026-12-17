"""Note 10 freeze: hash every input that determines what is sent, how it is budgeted, scored and analysed.

  PYTHONPATH=src python3 -m n10.freeze create note10-a    # data/frozen/FREEZE-note10-a.json (immutable)
  PYTHONPATH=src python3 -m n10.freeze verify note10-a
  PYTHONPATH=src python3 -m n10.freeze verify-all          # Note 10 + Note 09 + every Note 08 freeze / archive

Covered: the reused frozen harness (src/n08/*.py), src/n10/*.py, tests10/* (incl. the classifier fixtures),
budget/series_budget.py and its tests, configs/<set>.json, ANALYSIS-PLAN-<set>.md, data/main/<set>/* (stimuli,
oracle, validation, rendered family, EPISODE-MANIFEST.json = execution order, SERIES-BUDGET-at-freeze.json,
PROJECTIONS.json), proposals/note10-v1/*.
Not covered by design: budget/SERIES-BUDGET.json (series-wide; its Note 10 fields are checked against the frozen
copy at run time), execution.json (approvals), results/, ledger/.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

from n08.core import load_json, pretty_json, sha256_bytes

ROOT = Path(__file__).resolve().parents[2]


def frozen_paths(name):
    paths = sorted((ROOT / "src" / "n08").glob("*.py")) + sorted((ROOT / "src" / "n10").glob("*.py"))
    paths += sorted((ROOT / "tests10").glob("*.py")) + sorted((ROOT / "tests10").glob("*.json"))
    paths += [ROOT / "budget" / "series_budget.py", ROOT / "budget" / "test_series_budget.py",
              ROOT / "configs" / f"{name}.json", ROOT / f"ANALYSIS-PLAN-{name}.md"]
    paths += sorted((ROOT / "data" / "main" / name).glob("*"))
    paths += sorted((ROOT / "proposals" / "note10-v1").glob("*"))
    return [p for p in paths if p.is_file() and "__pycache__" not in p.parts]


def record_path(name):
    return ROOT / "data" / "frozen" / f"FREEZE-{name}.json"


def create(name):
    out = record_path(name)
    if out.exists():
        sys.exit(f"refusing to overwrite {out}; freezes are immutable (create a new revision)")
    rec = {"set": name, "created_at": datetime.now(timezone.utc).isoformat(),
           "files": {str(p.relative_to(ROOT)): sha256_bytes(p.read_bytes()) for p in frozen_paths(name)}}
    out.write_text(pretty_json(rec))
    print(f"froze {len(rec['files'])} files -> {out}")


def verify(name, quiet=False):
    p = record_path(name)
    if not p.exists():
        if not quiet:
            print(f"no freeze for {name}")
        return False
    rec = load_json(p)
    bad = [f for f, h in rec["files"].items() if not (ROOT / f).is_file() or sha256_bytes((ROOT / f).read_bytes()) != h]
    extra = [str(q.relative_to(ROOT)) for q in frozen_paths(name) if str(q.relative_to(ROOT)) not in rec["files"]]
    if not quiet:
        print("OK" if not bad and not extra else f"MISMATCH changed={bad} unfrozen={extra}")
    return not bad and not extra


def verify_history():
    from n09.freeze import verify as v09, verify_note08
    return verify_note08() and v09("note09-a", quiet=True)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "verify-all":
        a = verify_history()
        b = verify("note10-a")
        print("history (Note 08 + Note 09):", "OK" if a else "MISMATCH")
        sys.exit(0 if a and b else 1)
    name = sys.argv[2]
    if cmd == "create":
        create(name)
    else:
        sys.exit(0 if verify(name) else 1)
