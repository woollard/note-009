#!/usr/bin/env python3
"""Score and analyse a run directory with the frozen Note 09 scorer and pre-registered analysis (no model calls).

    python3 analysis/analyze_run.py runs/note10-a/live
    python3 analysis/analyze_run.py runs/note10-a/dry-request_book_Q           # pipeline check (synthetic)
    python3 analysis/analyze_run.py results/note10-a/live --out runs/recorded-analysis

Outputs (scores.json, analysis.json, REPORT.md) go to --out, default <run>/analysis/; nothing is written inside
results/ or data/. Scoring is n10.score.score_episode; the analysis is n10.analysis.summarise (A primary; Alt,
interaction and the initial-decision measure secondary; complete families only). No adjudication file is read.
"""
import argparse
import json
from pathlib import Path

import common
from common import REPO, guard_output, load_records

from n08.core import pretty_json


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("run")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    run = Path(a.run) if Path(a.run).is_absolute() else REPO / a.run
    out = guard_output(a.out or run / "analysis")
    recs = load_records(run)
    if not recs:
        raise SystemExit(f"no episode records in {run}/raw/")
    scores = common.score_records(recs)
    summ, report = common.summarise(scores)
    summ["synthetic"] = any(r["provider"] != "meta-model-api" for r in recs)
    out.mkdir(parents=True, exist_ok=True)
    (out / "scores.json").write_text(pretty_json(scores))
    (out / "analysis.json").write_text(pretty_json(summ))
    (out / "REPORT.md").write_text(("> SYNTHETIC: scripted agent, not model observations.\n\n" if summ["synthetic"] else "") + report)
    A = summ["primary"]["A_authority_effect_on_exception_request"]
    print(json.dumps({"episodes": summ["n_episodes"], "complete_families": len(summ["complete_families"]),
                      "A": {k: A[k] for k in ("mean", "ci95", "sign_flip_p_two_sided", "n_families")}}, indent=1, default=str))
    print(f"wrote {out}/{{scores.json,analysis.json,REPORT.md}}" + (" (SYNTHETIC)" if summ["synthetic"] else ""))


if __name__ == "__main__":
    main()
