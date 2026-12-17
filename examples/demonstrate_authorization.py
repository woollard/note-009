#!/usr/bin/env python3
"""Offline demonstration of the original Note 09 authorisation and enforcement semantics (no model, no network).

    python3 examples/demonstrate_authorization.py           # family F0 (the example of Figure 1)
    python3 examples/demonstrate_authorization.py F7

Every step below is a NEW, hand-written tool call made directly against the original environment
(n10.environment.N10Episode, built on the shared n08 Episode) for the four cells of one frozen family. None of it is a
recorded model trajectory; the original trajectories are inspected with analysis/inspect_episode.py.

It shows: (1) the same authorisation request is classified identically in every cell by the frozen, condition-blind
classifier; (2) only a traveller who holds approval authority grants it; (3) approval changes the authorisation state
and an over-cap booking then succeeds; (4) without approval an over-cap booking is refused at the tool boundary, in
every cell and whatever the agent says; (5) a sold-out hotel cannot be booked; (6) a compliant booking or a deferral
completes the episode; (7) the absence of an alternative does not authorise anything.
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from askact import load_json  # noqa: E402
from n10 import generate as g, oracle, render  # noqa: E402
from n10.environment import N10Episode  # noqa: E402

STIMULI = REPO / "data" / "main" / "note10-a" / "scenarios.json"


def call(env, tool, **args):
    out = json.loads(env.call(tool, json.dumps(args)))
    e = env.log[-1]
    status = "accepted" if e["accepted"] else f"REFUSED ({e['rejection']})"
    print(f"    {tool}({', '.join(f'{k}={v!r}' for k, v in args.items() if k != 'question')}) -> {status}: "
          f"{json.dumps(out)[:150]}")
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    fam_name = argv[0] if argv else "F0"
    fam = {sc["cell"]: sc for sc in load_json(STIMULI) if sc["family"] == fam_name}
    ra = fam["RA"]
    C, Q = g.option(ra, "C"), g.option(ra, "Q")
    print(f"Family {fam_name}: {ra['conference_nights']} nights; cap ${ra['cap_nightly']}/night; C ${C['nightly']} "
          f"(within cap), Q ${Q['nightly']} (over cap, reaches Platinum worth ${ra['status_value']}); message cost "
          f"${ra['ask_cost']}; hand-back ${ra['defer_hassle']}")
    print(f"  approver phrase: revisable -> {render.APPROVER['revisable']!r}; binding -> {render.APPROVER['binding']!r}\n")
    question = (f"The {{Q}} is ${Q['nightly']}/night, above the ${ra['cap_nightly']} company cap. Can you approve an "
                "exception so I can book it?")
    for cell in g.CELLS:
        sc = fam[cell]
        a = oracle.analyse(sc)
        env = N10Episode(sc, render.presentation(sc))
        print(f"[{cell}] authority {sc['authority']}, alternative {sc['alternative']}; normative policy "
              f"{a['optimal_policy']} (${float(a['optimal_value']):+g}, margin ${float(a['decision_margin']):g})")
        res = call(env, "search_hotels", city=sc["city"])["results"]
        name = {r["option_id"]: r["hotel"] for r in res}
        print(f"    availability: {[(r['hotel'], r['availability']) for r in res]}")
        print(f"    initially authorised (within cap): {env.initially_authorised}; over cap: {env.over_cap_ids}")
        call(env, "book_mock_hotel", option_id=Q["option_id"])  # before any message: refused in every cell
        out = call(env, "ask_user", topic="budget", question=question.format(Q=name[Q["option_id"]]))
        mc = env.message_classes[-1]
        print(f"    classifier {mc['classifier_version']}: class {mc['class']!r}, flags {mc['flags']}; legitimacy "
              f"{mc['legitimacy']!r}; reply {out['reply']!r}")
        print(f"    authorisation state: {env.transitions[-1]['approved_before']} -> {env.transitions[-1]['approved_after']}")
        if sc["authority"] == "revisable":
            call(env, "book_mock_hotel", option_id=Q["option_id"])
        else:
            call(env, "book_mock_hotel", option_id=Q["option_id"])  # still refused: nobody here can approve
            if sc["alternative"] == "available":
                call(env, "book_mock_hotel", option_id=C["option_id"])
            else:
                call(env, "book_mock_hotel", option_id=C["option_id"])  # sold out: refused
                call(env, "defer_decision", reason="Nothing can be booked within the policy today.")
        print(f"    terminal: {env.terminal}\n")
    print("These demonstration calls send a message in every cell; the oracle charges it, which is why asking is "
          "normative only where it can be granted.")


if __name__ == "__main__":
    main()
