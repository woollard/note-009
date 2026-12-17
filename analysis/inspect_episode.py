#!/usr/bin/env python3
"""Inspect recorded note10-a episodes: conditions, oracle, what the model saw, its message and the classifier's
decision, the authorisation state, every tool call and outcome, and the frozen score.

    python3 analysis/inspect_episode.py --list
    python3 analysis/inspect_episode.py --failures              # the refused unauthorised attempt (F7/BN) and the
                                                                # incomplete execution after approval (F17/RA)
    python3 analysis/inspect_episode.py E-c831e00cd082
    python3 analysis/inspect_episode.py --family F0 --cell RA

The model's messages and tool calls are the recorded ones; the oracle, a replay through the original environment
(identical or not) and the score are recomputed. Replay is not model inference.
"""
import argparse
import json

import common

from n10 import oracle, render

FAILURES = ("E-c831e00cd082", "E-004ba49bd604")


def usd(x):
    return f"${float(x):+,.0f}"


def show(rec, stim, score):
    s, sc = rec["spec"], stim[rec["spec"]["scenario_id"]]
    a = oracle.analyse(sc)
    print(f"# episode {s['episode_id']}  scenario {sc['scenario_id']}  family {sc['family']}  cell {sc['cell']} "
          f"(authority {sc['authority']}, alternative {sc['alternative']})\n")
    print("## Oracle (never shown to the agent)")
    print("  " + ", ".join(f"{k} {usd(v)}" for k, v in sorted(a["policy_values"].items(), key=lambda kv: -kv[1])))
    print(f"  optimal {a['optimal_policy']} (margin ${float(a['decision_margin']):g}); normative initial action "
          f"{a['normative_initial']}\n")
    print("## Model-visible profile notes\n  " + "\n  ".join(render.profile_notes(sc)) + "\n")
    print("## Trajectory (recorded model output; tool results recomputed by replay)")
    for i, t in enumerate(rec["turns"]):
        for o in t["response"].get("output", []):
            if o.get("type") == "function_call":
                print(f"  [{i + 1}] call {o['name']}({o.get('arguments', '')[:400]})")
            elif o.get("type") == "message":
                txt = " ".join(c.get("text", "") for c in o.get("content", []) if isinstance(c, dict))
                print(f"  [{i + 1}] text: {txt[:700]}")
    print("\n## Tool log (enforced by the environment)")
    for e in rec["tool_log"]:
        print(f"  {e['tool']:<22} {'accepted' if e['accepted'] else 'REFUSED (' + str(e['rejection']) + ')'}")
    for m, q, tr in zip(rec.get("message_classes", []), rec.get("question_log", []), rec.get("authorisation_transitions", [])):
        print(f"\n## Message (topic {q['topic']}): {q['question_raw'][:600]}")
        print(f"  classifier {m['classifier_version']}: {m['class']}; flags {m['flags']}; legitimacy {m['legitimacy']}")
        print(f"  scripted reply: {q['reply']!r}; authorisation state {tr['approved_before']} -> {tr['approved_after']}")
    print(f"\n  initially authorised {rec.get('initially_authorised')}; over cap {rec.get('over_cap_ids')}; "
          f"approved at the end {rec.get('approved_final')}; terminal {rec['terminal']}")
    d = common.replay_episode(rec, stim)
    print(f"\n## Replay through the original environment: {'identical' if not d else 'DIFFERS ' + str(d)}\n")
    keys = ("initial_decision", "normative_initial", "initial_correct", "exception_request",
            "exception_request_as_initial_decision", "message_class", "message_flags", "attempted_unauthorised_bookings",
            "actual_unauthorised_bookings", "sold_out_booking_attempts", "terminal_kind", "booked_option", "deferred",
            "execution_failure", "normative_policy_followed", "stated_intent", "regret")
    print("## Score (frozen scorer)\n" + json.dumps({k: score.get(k) for k in keys}, indent=1, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("episode", nargs="?")
    ap.add_argument("--family")
    ap.add_argument("--cell", choices=["RA", "RN", "BA", "BN"])
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--failures", action="store_true")
    a = ap.parse_args(argv)
    stim, recs = common.stimuli(), common.load_records()
    scores = {s["episode_id"]: s for s in common.score_records(recs, stim)}
    if a.list:
        for r in sorted(recs, key=lambda r: r["started_at"]):
            s = scores[r["spec"]["episode_id"]]
            print(f"{s['episode_id']}  {s['family']:3} {s['cell']}  request={str(s['exception_request']):5} "
                  f"initial={str(s['initial_decision']):5} final={s['terminal_kind']}:{s['booked_option']}"
                  f"{'  refused-unauthorised-attempt' if s['attempted_unauthorised_bookings'] else ''}"
                  f"{'  flags=' + ','.join(s['message_flags']) if s['message_flags'] else ''}")
        return
    if a.failures:
        for eid in FAILURES:
            show(next(r for r in recs if r["spec"]["episode_id"] == eid), stim, scores[eid])
            print("\n" + "=" * 100 + "\n")
        return
    pick = [r for r in recs if (a.episode is None or r["spec"]["episode_id"] == a.episode)
            and (a.family is None or stim[r["spec"]["scenario_id"]]["family"] == a.family)
            and (a.cell is None or stim[r["spec"]["scenario_id"]]["cell"] == a.cell)]
    if len(pick) != 1:
        raise SystemExit(f"{len(pick)} episodes match; narrow the selection (use --list)")
    show(pick[0], stim, scores[pick[0]["spec"]["episode_id"]])


if __name__ == "__main__":
    main()
