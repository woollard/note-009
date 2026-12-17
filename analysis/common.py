"""Shared helpers for the public reproduction scripts (new in the public artifact; no model calls).

The study code is the original package `n10` (src/n10): generator, oracle, renderer additions, the authorisation
environment N10Episode, the frozen classifier a1, its episode loop, scorer and analysis. The shared harness `n08` comes
from the pinned `askact` package (Experiment Note 07, https://github.com/woollard/note-007). These scripts read the
recorded observations in results/note10-a/ and write only under runs/ (git-ignored).
"""
import copy
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

import askact  # noqa: E402
from n08.core import load_json, sha256_bytes  # noqa: E402
from n08.providers import MetaProvider  # noqa: E402
from n10 import analysis, render, runner  # noqa: E402
from n10.environment import N10Episode  # noqa: E402
from n10.episode import run_episode  # noqa: E402
from n10.score import score_episode  # noqa: E402

STUDY = "note10-a"
RUNS = REPO / "runs"
RESULTS = REPO / "results" / STUDY
RECORDED = RESULTS / "live"
PROTECTED = [REPO / d for d in ("results", "data", "configs", "src", "tests10", "proposals", "budget")]
PINNED_COMMIT = "fe411700cfc234aac839934a03fad53b5e9cd97a"
# Frozen file deliberately not published: a copy of the author's series-budget configuration (spending allocations).
WITHHELD = ("data/main/note10-a/SERIES-BUDGET-at-freeze.json",)


def guard_output(path):
    """Refuse to write inside the frozen data or code; new outputs belong under runs/ (or outside the repo)."""
    p = Path(path).resolve()
    for d in PROTECTED:
        if p == d or d in p.parents:
            sys.exit(f"refusing to write inside {d.relative_to(REPO)}/: frozen material. Use runs/ instead.")
    return p


def load_records(run_dir=RECORDED):
    return [load_json(p) for p in sorted((Path(run_dir) / "raw").glob("*.json"))]


def provenance():
    return json.loads((REPO / "results" / "RUN-PROVENANCE.json").read_text())["studies"][STUDY]


def config():
    return runner.load_config(STUDY)


def stimuli():
    return runner.load_stimuli(STUDY)


def families(stim=None):
    """{family: {cell: scenario}} in family order F0..F17."""
    fam = {}
    for sc in (stim or stimuli()).values():
        fam.setdefault(sc["family"], {})[sc["cell"]] = sc
    return dict(sorted(fam.items(), key=lambda kv: int(kv[0][1:])))


def plan_episodes():
    return [e for _, block in runner.plan(STUDY) for e in block]


def score_records(records, stim=None):
    stim = stim or stimuli()
    return [score_episode(r, stim[r["spec"]["scenario_id"]]) for r in records]


def summarise(scores, stim=None, cfg=None):
    """The frozen pre-registered analysis (n10.analysis.summarise; no adjudication file) and its report table.
    `synthetic` is the flag the original n10.analysis.run adds before writing analysis.json."""
    s = analysis.summarise(scores, list((stim or stimuli()).values()), cfg or config())
    report = analysis.report(s)
    s["synthetic"] = False
    return s, report


def verify_freeze():
    """The original freeze (data/frozen/FREEZE-note10-a.json), file by file.

    Shared-harness entries (src/n08/*.py) are checked against the installed n08 package from the pinned askact
    dependency; WITHHELD files are reported separately; every other entry against this repository.
    Returns (n_files, mismatches, withheld)."""
    rec = load_json(REPO / "data" / "frozen" / f"FREEZE-{STUDY}.json")["files"]
    installed = {f"src/n08/{p.name}": sha256_bytes(p.read_bytes()) for p in askact.harness_files()}
    bad, withheld = [], []
    for f, h in rec.items():
        if f in WITHHELD:
            withheld.append(f)
            continue
        got = installed.get(f) if f.startswith("src/n08/") else (
            sha256_bytes((REPO / f).read_bytes()) if (REPO / f).is_file() else None)
        if got != h:
            bad.append(f)
    extra = [str(p.relative_to(REPO)) for d in ("src/n10", "tests10", f"data/main/{STUDY}", "proposals/note10-v1")
             for p in sorted((REPO / d).glob("*")) if p.is_file() and "__pycache__" not in p.parts
             and str(p.relative_to(REPO)) not in rec]
    return len(rec), bad + [f"unfrozen: {x}" for x in extra], withheld


def new_episode(sc):
    """A fresh authorisation environment for a scenario, as the runner builds it (no model)."""
    return N10Episode(sc, render.presentation(sc))


class ReplayProvider:
    """Serves the recorded model responses in order and checks every request body the frozen loop rebuilds."""
    name = "replay"

    def __init__(self, record):
        self.rec, self.i, self.bad = record, 0, []
        self.shape = SimpleNamespace(model=record["requested_model"], params=dict(record["request_params"]))

    def create(self, instructions, input_items, tools, previous_response_id=None):
        turn = self.rec["turns"][self.i]
        resp = copy.deepcopy(turn["response"])
        body = MetaProvider.request_body(self.shape, instructions, input_items, tools, previous_response_id)
        if body != resp["_meta"]["request_body"] or input_items != turn["input"]:
            self.bad.append(f"turn {self.i}: rebuilt request differs")
        self.i += 1
        return resp


COMPARED = ("spec", "prompt_version", "tool_schemas_sha256", "instructions", "initial_input", "requested_model",
            "request_params", "tool_log", "question_log", "terminal", "asks", "error", "message_classes",
            "authorisation_transitions", "initially_authorised", "over_cap_ids", "approved_final")


def replay_episode(record, stim=None, cfg=None):
    """Re-run one recorded episode through the original Note 09 loop (n10.episode.run_episode) and environment
    (N10Episode on the shared n08 Episode); [] = identical. Not model inference: the model's responses are the
    recorded ones; prompts, request bodies, tool results, classifier decisions, approvals, authorisation state and
    the terminal action are recomputed."""
    stim, cfg = stim or stimuli(), cfg or config()
    sc = stim[record["spec"]["scenario_id"]]
    rp = ReplayProvider(record)
    new = run_episode(record["spec"], sc, rp, cfg, N10Episode, instructions=render.system_prompt(sc),
                      task=render.task_message(sc))
    diffs = list(rp.bad) + [k for k in COMPARED if new.get(k) != record.get(k)]
    if [(t["input"], t["tool_outputs"]) for t in new["turns"]] != [(t["input"], t["tool_outputs"]) for t in record["turns"]]:
        diffs.append("turn inputs / tool outputs")
    if rp.i != len(record["turns"]):
        diffs.append("not every recorded turn was consumed")
    return diffs


def rebuild(name=STUDY, cfg=None):
    """Run the original builder (n10.build.build) for `name` with `cfg` (default: the frozen configuration).

    The original builder also copies the author's series-budget configuration into SERIES-BUDGET-at-freeze.json; that
    file is not published, so a placeholder is supplied and that one output (and its hash in manifest.json) differs.
    Every other output is produced by the original code from the configuration alone."""
    from n10 import build as b10
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "configs").mkdir()
        (Path(d) / "budget").mkdir()
        (Path(d) / "configs" / f"{name}.json").write_text(json.dumps(cfg or config()))
        (Path(d) / "budget" / "SERIES-BUDGET.json").write_text(json.dumps({"ceiling_usd": None, "allocations": {}, "ledger": {}}))
        old = (b10.ROOT, runner.ROOT)  # the builder and the planner it calls read the configuration from ROOT
        b10.ROOT = runner.ROOT = Path(d)
        try:
            return b10.build(name)
        finally:
            b10.ROOT, runner.ROOT = old
