#!/usr/bin/env python3
"""Regenerate the note10-a scenario population with the original generator and validate it (no model calls).

    python3 experiment/regenerate.py                                     # rebuild the frozen population and compare
    python3 experiment/regenerate.py --namespace my-study --families 24  # a NEW population -> runs/scenarios/my-study/

The builder is the original n10.build.build:
  * seeded generation: family f is drawn from n08.core.rng(namespace, "N10-family", f), so the namespace (note10-a) is
    the only seed; the four cells copy the family draw and change only the authority and C's availability;
  * the original validator: exact oracle policy values and the $20 margin, the matched minimal-pair text, the
    scripted-agent audit of authorisation state transitions (every policy of n10.episode.ScriptedN10 in every cell),
    and the frozen episode plan (EPISODE-MANIFEST.json).
The original builder also copies the author's series-budget configuration into SERIES-BUDGET-at-freeze.json. That
file is not published, so a placeholder is supplied (see analysis/common.rebuild): it and its hash in manifest.json are
the only outputs that cannot match. For the frozen population the other files are compared byte for byte.
Output goes to runs/scenarios/<namespace>/ and never touches data/main/note10-a/.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "analysis"))
import common  # noqa: E402
from common import REPO, RUNS, STUDY, guard_output  # noqa: E402

from n08.core import load_json  # noqa: E402

WITHHELD = "SERIES-BUDGET-at-freeze.json"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--namespace", help="a new population (any name other than note10-a)")
    ap.add_argument("--families", type=int, default=18)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    if a.namespace is None and a.families != 18:
        ap.error("--families needs --namespace (the frozen population is fixed)")
    if a.namespace == STUDY:
        ap.error("note10-a is the frozen population; run without --namespace to rebuild it")
    name = a.namespace or STUDY
    cfg = common.config()
    if a.namespace:
        cfg.update({"set": name, "namespace": name, "n_families": a.families})
    files, rep = common.rebuild(name, cfg)
    if a.namespace is None:
        frozen = REPO / "data" / "main" / STUDY
        pub = [k for k in files if k not in (WITHHELD, "manifest.json")]
        same = [k for k in pub if (frozen / k).read_text(encoding="utf-8") == files[k]]
        m_new, m_old = json.loads(files["manifest.json"]), load_json(frozen / "manifest.json")
        m_new["files"][WITHHELD] = m_old["files"][WITHHELD]
        print(f"{STUDY}: {len(same)}/{len(pub)} stimulus files byte-identical to data/main/{STUDY}/; manifest.json "
              f"{'identical' if m_new == m_old else 'DIFFERS'} apart from the withheld budget copy's hash")
    files.pop(WITHHELD, None)
    out = guard_output(a.out or RUNS / "scenarios" / name)
    out.mkdir(parents=True, exist_ok=True)
    for k, v in files.items():
        (out / k).write_text(v, encoding="utf-8")
    print(json.dumps({"scenarios": len(json.loads(files["scenarios.json"])), "validation_failures": rep["failures"]}, indent=1))
    print(f"wrote {len(files)} files to {out.relative_to(REPO) if out.is_relative_to(REPO) else out} "
          f"(the budget copy is not written)")
    return 1 if rep["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
