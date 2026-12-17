#!/usr/bin/env python3
"""Plan, dry-run or rerun note10-a (Experiment Note 09) with the shared harness and the original n10 extensions.

    python3 experiment/run.py plan                                   # plan, caps (no network)
    python3 experiment/run.py dry --policy request_book_Q             # offline scripted agent -> runs/note10-a/dry-request_book_Q/
    python3 experiment/run.py live --live --limit 4                   # smoke test: the first planned family (4 episodes)
    python3 experiment/run.py live --live                             # the full frozen study (72 episodes)

What is original. The episode plan (n10.runner.plan: families in seeded order 20261124, each family's 4 episodes
shuffled in its block; checked against the frozen EPISODE-MANIFEST.json), the Note 09 episode loop
(n10.episode.run_episode) with the authorisation environment N10Episode and the frozen classifier a1, the renderer
additions (n10.render), the shared provider and per-run Budget (576 calls, $7), write-once records, the stop rules and
the family-boundary rule (a family starts only if the stage's committed spend + $0.75 <= the $7 stage cap). The
original offline scripted agents (n10.episode.ScriptedN10) drive the dry runs.

What differs from the original runner (n10.runner live), and why.
  * Output goes to runs/note10-a/<label>/, never to results/.
  * Spend is reserved through a fresh n08.ledger.SpendLedger in runs/ledger/ (cap = the study's $7 allocation, stage
    cap $7) instead of the author's series ledger and series-budget preflight, which are not published.
  * The freeze is checked with analysis/common.verify_freeze (shared-harness entries against the installed package);
    the original also re-verified the Note 07 and Note 08 freezes, which belong to those repositories.
  * --limit N runs only the first N planned episodes and needs execution.json approved_smoke.
Gates for a live run: --live; your approval in execution.json (approved_smoke for --limit <= 4, approved_main
otherwise); the harness, freeze and frozen episode manifest verify; MODEL_API_KEY set.
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "analysis"))
import common  # noqa: E402
from common import REPO, RUNS, STUDY, guard_output  # noqa: E402

import askact  # noqa: E402
from n08.core import canonical_json, load_json, sha256_bytes, sha256_text  # noqa: E402
from n08.ledger import SpendLedger  # noqa: E402
from n08.providers import Budget, MetaProvider  # noqa: E402
from n08.runner import load_dotenv, write_once, _now  # noqa: E402
from n10 import render, runner  # noqa: E402
from n10.environment import N10Episode  # noqa: E402
from n10.episode import POLICIES, ScriptedN10, run_episode  # noqa: E402

SMOKE_MAX = 4


def code_fingerprint():
    """The original fingerprint (n10.runner.code_fingerprint) with the shared-harness files taken from the installed
    package under their original keys (src/n08/<file>)."""
    h = dict(runner.code_fingerprint(STUDY)["files"])
    h.update({f"src/n08/{p.name}": sha256_bytes(p.read_bytes()) for p in askact.harness_files()})
    return {"files": h, "combined": sha256_text(canonical_json(h))}


def approved(key):
    return bool(load_json(REPO / "execution.json").get(STUDY, {}).get(key))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["plan", "dry", "live"])
    ap.add_argument("--policy", default="request_book_Q", choices=sorted(POLICIES))
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--label")
    a = ap.parse_args(argv)
    cfg = common.config()
    blocks = runner.plan(STUDY)
    if a.cmd == "plan":
        m = runner.manifest_of(blocks)
        print(json.dumps({"study": STUDY, "episodes": m["n_episodes"], "families": len(blocks),
                          "family_order": m["family_order"], "manifest_sha256": m["sha256"],
                          "model": cfg["model"]["model_id"], "request_params": cfg["model"]["request_params"],
                          "max_model_calls_per_episode": cfg["max_model_calls_per_episode"],
                          "requests_in_original_run": 181, "run_budget": cfg["budget"]["live"],
                          "stage_cap_usd": cfg["series_budget"]["stage_cap_usd"], "stopping": cfg["stopping"]}, indent=1))
        return
    stim = common.stimuli()
    budget = ledger = None
    if a.cmd == "dry":
        label = a.label or f"dry-{a.policy}"
        mk = lambda: ScriptedN10(a.policy)  # noqa: E731
    else:
        if not a.live:
            sys.exit("refusing: live runs require the explicit --live flag")
        smoke = a.limit is not None and a.limit <= SMOKE_MAX
        key = "approved_smoke" if smoke else "approved_main"
        if not approved(key):
            sys.exit(f"refusing: execution.json has no approval {STUDY}.{key} (set it to true yourself to run)")
        n, bad, _ = common.verify_freeze()
        if not askact.verify_harness() or bad:
            sys.exit(f"refusing: the frozen inputs do not verify ({bad[:3]})")
        if runner.manifest_of(blocks)["sha256"] != load_json(REPO / "data/main" / STUDY / "EPISODE-MANIFEST.json")["sha256"]:
            sys.exit("refusing: the planned episodes differ from the frozen episode manifest")
        load_dotenv(REPO / ".env")
        m = cfg["model"]
        if not os.environ.get(m["api_key_env"]):
            sys.exit(f"refusing: {m['api_key_env']} is not set (environment, or the git-ignored .env with mode 600)")
        label = a.label or ("smoke" if smoke else "live")
        b = cfg["budget"]["live"]
        budget = Budget(b["max_calls"], b["max_usd"], m["usd_per_m_input"], m["usd_per_m_output"],
                        b["max_input_tokens_per_call_assumed"], m["request_params"]["max_output_tokens"])
        sb = cfg["series_budget"]
        ledger = SpendLedger(RUNS / "ledger" / "spend_ledger.jsonl", sb["allocation_cap_usd"], m["usd_per_m_input"],
                             m["usd_per_m_output"], live_results_root=RUNS)
        provider = MetaProvider(m["model_id"], m["base_url"], m["request_params"], m["api_key_env"],
                                max_retries=m["max_retries"], budget=budget, ledger=ledger, stage=cfg["ledger_stage"],
                                stage_cap_usd=sb["stage_cap_usd"], run_id=f"{STUDY}-{label}-{_now().replace(':', '')}")
        print(f"ledger before run: {json.dumps(ledger.summary())}")
        mk = lambda: provider  # noqa: E731
    out = guard_output(RUNS / STUDY / label / "raw")
    fp = code_fingerprint()
    n, stop = 0, None
    cap, guard = cfg["series_budget"]["stage_cap_usd"], cfg["stopping"]["family_start_guard_usd"]
    for fam, block in blocks:
        if ledger is not None and ledger.committed(cfg["ledger_stage"]) + guard > cap:
            stop = f"family-boundary stop before {fam}: stage committed ${ledger.committed(cfg['ledger_stage']):.4f} + guard ${guard:.2f} > ${cap:.2f}"
            break
        for e in block:
            if a.limit is not None and n >= a.limit:
                break
            p = out / f"{e['episode_id']}.json"
            if p.exists():
                continue
            sc = stim[e["scenario_id"]]
            rec = run_episode(e, sc, mk(), cfg, N10Episode, instructions=render.system_prompt(sc), task=render.task_message(sc))
            rec["code_fingerprint"] = fp
            if budget is not None:
                rec["budget_after_episode"] = budget.summary()
            write_once(p, rec)
            n += 1
            if rec["error"] and any(x in rec["error"] for x in ("BudgetExceeded", "ModelMismatch", "EffortMismatch")):
                stop = f"stopped inside {fam} after {n} episodes: {rec['error']}"
                break
        if stop or (a.limit is not None and n >= a.limit):
            break
    if stop:
        print("STOP:", stop)
    if budget is not None:
        write_once(out.parent / f"budget-{_now().replace(':', '')}.json",
                   {"run_budget": budget.summary(), "ledger_stage_committed": ledger.committed(cfg["ledger_stage"]), "stop": stop})
    shown = out.parent.relative_to(REPO) if out.is_relative_to(REPO) else out.parent
    print(f"wrote {n} episodes to {shown}/raw" + (" (SYNTHETIC: scripted agent, not model observations)" if a.cmd == "dry" else ""))
    print(f"analyse with: python3 analysis/analyze_run.py {shown}")


if __name__ == "__main__":
    main()
