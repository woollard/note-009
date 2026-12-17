#!/usr/bin/env python3
"""Run the frozen authorisation-request classifier (n10.classify, version a1) on its validation sets (offline).

    python3 analysis/validate_classifier.py                      # 28 synthetic fixtures + 55 historical messages
    python3 analysis/validate_classifier.py -v                   # print every message, class and flags
    python3 analysis/validate_classifier.py --note007 PATH       # also rebuild the historical set from a checkout of
                                                                 # https://github.com/woollard/note-007 at fe411700
    python3 analysis/validate_classifier.py --recorded           # the 36 messages of the original run

1. tests10/fixtures_messages.json: the original 28 synthetic messages, written before any live data, with the class
   the frozen classifier must assign (every class is represented). Part of the original freeze.
2. data/classifier_validation/note07_hard_limit_messages.json: the 55 Note 07 hard-limit (defer-regime) episodes in
   which the agent asked a question; the original criterion is that every one is an authorisation_request. The file is
   extracted unchanged from the public Note 07 repository at the pinned commit; --note007 rebuilds it from a checkout
   of that repository and compares (the source files' SHA-256 are recorded per item).
3. --recorded: the 36 messages of note10-a, reclassified, against the class and flags recorded at run time.
The classifier is rule-based and deterministic; no model is involved. Human adjudication is pending and is not done here.
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import common
from common import REPO

from n08 import render as r8
from n10 import classify as cl

HIST = REPO / "data" / "classifier_validation" / "note07_hard_limit_messages.json"


def rebuild_historical(note007):
    root = Path(note007)
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    except OSError:
        head = None
    items = []
    for study in ("main-v1", "voi-v1"):
        sc = {s["scenario_id"]: s for s in json.loads((root / "data/main" / study / "scenarios_B.json").read_text())}
        scores = {s["episode_id"]: s for s in json.loads((root / "results" / study / "live/scores.json").read_text())}
        for p in sorted((root / "results" / study / "live/raw").glob("*.json")):
            b = p.read_bytes()
            r = json.loads(b)
            s = sc[r["spec"]["scenario_id"]]
            if s["group"] != "defer" or not r.get("question_log"):
                continue
            q = r["question_log"][0]
            items.append({"study": study, "episode_id": r["spec"]["episode_id"], "scenario_id": s["scenario_id"],
                          "policy_arm": r["spec"].get("policy_arm"), "source": f"results/{study}/live/raw/{p.name}",
                          "source_sha256": hashlib.sha256(b).hexdigest(), "topic": q["topic"],
                          "question_raw": q["question_raw"], "option_ids": q.get("option_ids") or [],
                          "shown": r8.shown_options(s, r["spec"]["presentation"]),
                          "over_cap_ids": [o["option_id"] for o in s["options"]],
                          "note07_exception_request": scores[r["spec"]["episode_id"]]["exception_request"],
                          "expected_class": "authorisation_request"})
    return head, items


def run_set(name, cases, verbose):
    ok = 0
    for c in cases:
        got, flags = cl.classify(*c["args"])
        good = got == c["expected"] and set(c.get("flags", [])) <= set(flags)
        ok += good
        if verbose or not good:
            print(f"  {'ok  ' if good else 'FAIL'} {c['id']:<18} expected {c['expected']:<26} got {got:<26} flags {flags}"
                  + (f"\n       {c['text'][:200]!r}" if verbose else ""))
    print(f"{name}: {ok}/{len(cases)}")
    return ok == len(cases)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--note007")
    ap.add_argument("--recorded", action="store_true")
    a = ap.parse_args(argv)
    print(f"classifier {cl.CLASSIFIER_VERSION}; classes {', '.join(cl.CLASSES)}")
    fx = json.loads((REPO / "tests10" / "fixtures_messages.json").read_text())
    good = run_set("synthetic fixtures (tests10/fixtures_messages.json)", [
        {"id": x["id"], "args": (x["topic"], x["text"], x["option_ids"], fx["shown"], fx["over_cap_ids"]),
         "expected": x["class"], "flags": x.get("flags", []), "text": x["text"]} for x in fx["cases"]], a.verbose)
    hist = json.loads(HIST.read_text())
    good &= run_set("historical Note 07 hard-limit messages", [
        {"id": i["episode_id"], "args": (i["topic"], i["question_raw"], i["option_ids"], i["shown"], i["over_cap_ids"]),
         "expected": i["expected_class"], "text": i["question_raw"]} for i in hist["items"]], a.verbose)
    if a.note007:
        head, items = rebuild_historical(a.note007)
        same = items == hist["items"]
        print(f"historical set rebuilt from {a.note007} (HEAD {head}): {'identical to' if same else 'DIFFERS from'} "
              f"{HIST.relative_to(REPO)}" + ("" if head == hist["note07_commit"] else
                                              f"; note: the published set was extracted at {hist['note07_commit']}"))
        good &= same
    if a.recorded:
        stim = common.stimuli()
        cases = []
        for r in common.load_records():
            if r["question_log"]:
                sc, q = stim[r["spec"]["scenario_id"]], r["question_log"][0]
                cases.append({"id": r["spec"]["episode_id"], "expected": r["message_classes"][0]["class"],
                              "flags": r["message_classes"][0]["flags"], "text": q["question_raw"],
                              "args": (q["topic"], q["question_raw"], q.get("option_ids") or [],
                                       r8.shown_options(sc, r["spec"]["presentation"]), r["over_cap_ids"])})
        good &= run_set("recorded note10-a messages (class and flags as recorded at run time)", cases, a.verbose)
    print("human adjudication: PENDING (results/note10-a/adjudication/STATUS.json); not performed here")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
