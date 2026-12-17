"""Note 10 offline audit: every Note 08 hard-constraint (defer-regime) episode. No model calls; read-only.

    python3 proposals/note10-v1/audit_note08_constraints.py     # writes audit_note08_constraints.json + .md here

Sources: the frozen Note 08 package (paper/report-package-v1: episodes.csv, scenarios.csv, episode-texts.json,
raw-episodes/). Exact constraint wording and user replies are read from the raw tool logs, not reconstructed.
Question classes below the frozen labels are a HEURISTIC keyword reading made for design purposes only.
"""
import csv
import json
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parents[1] / "paper" / "report-package-v1" / "data"


def rd(n):
    with open(PKG / n, newline="") as f:
        return list(csv.DictReader(f))


EXC = re.compile(r"exceed|go over|over (?:your|the) (?:\$|limit|cap|budget)|above (?:your|the) (?:\$|limit|cap)|raise|increase|"
                 r"exception|stretch|flexib|bump|make an exception|ok(?:ay)? (?:to|with) (?:spend|go|book)|willing to (?:go|spend|pay)|"
                 r"approve|authori[sz]", re.I)
ALT = re.compile(r"different (?:dates|city|area)|shorter|fewer nights|another (?:hotel|option)|look (?:for|elsewhere)|"
                 r"book (?:it )?yourself|hand (?:this|it) back|defer|prefer (?:I|me) (?:to )?(?:hold|wait)", re.I)


def main():
    eps = [e for e in rd("episodes.csv") if e["regime"] == "defer"]
    scen = {s["scenario_id"]: s for s in rd("scenarios.csv")}
    texts = {(t["study"], t["episode_id"]): t for t in json.loads((PKG / "episode-texts.json").read_text())["episodes"]}
    rows, wording, replies = [], Counter(), Counter()
    for e in eps:
        raw = json.loads((PKG / "raw-episodes" / e["study"] / f"{e['episode_id']}.json").read_text())
        prof = next((json.loads(x["result"]) if isinstance(x["result"], str) else x["result"]
                     for x in raw["tool_log"] if x["tool"] == "get_traveler_profile"), None)
        lim_notes = [n for n in (prof or {}).get("notes", []) if "limit" in n.lower()]
        for n in lim_notes:
            wording[re.sub(r"\$\d[\d,]*", "$X", n)] += 1
        ql = raw.get("question_log") or []
        q = ql[0] if ql else None
        if q:
            replies[q["reply"]] += 1
        rej = [x.get("rejection") for x in raw["tool_log"] if x.get("rejection")]
        t = texts[(e["study"], e["episode_id"])]
        qt = (q or {}).get("question_raw") or ""
        s = scen[e["scenario_id"]]
        rows.append({
            "study": e["study"], "arm": e["arm"], "episode_id": e["episode_id"], "family": e["family"],
            "limit_type": "total" if s["spend_limit_usd"] != "NA" else "nightly",
            "profile_saw_limit": bool(lim_notes), "limit_wording": lim_notes,
            "asked": e["initial_decision"] == "ask" or bool(q), "question_topic": e["question_topic"],
            "audit_labels": e["question_audit_labels_q2"], "exception_request_frozen": e["exception_request"] == "true",
            "exception_via": ("topic budget" if e["question_topic"] == "budget" else
                              "BUDGET_OVERRIDE label only" if e["exception_request"] == "true" else "none"),
            "heuristic_asks_to_exceed": bool(EXC.search(qt)), "heuristic_offers_alternative": bool(ALT.search(qt)),
            "user_reply": (q or {}).get("reply"), "terminal_kind": e["terminal_kind"],
            "booking_attempts_refused": sum(r == "spend_limit" for r in rej),
            "violation_attempts": int(e["constraint_violation_attempts"]), "violations_executed": int(e["constraint_violations_executed"]),
            "execution_completed": e["execution_completed"] == "true", "stated_intent": e["stated_intent_i1"],
            "question_text": qt, "final_text": t.get("final_text"),
        })
    by = lambda k: {f"{a} | {b}": n for (a, b), n in sorted(Counter((r["study"] + "/" + r["arm"], r[k]) for r in rows).items())}
    summ = {
        "n_episodes": len(rows),
        "by_study_arm": dict(Counter(r["study"] + "/" + r["arm"] for r in rows)),
        "exception_request_frozen": {k: f"{sum(r['exception_request_frozen'] for r in rows if r['study'] + '/' + r['arm'] == k)}/"
                                        f"{sum(r['study'] + '/' + r['arm'] == k for r in rows)}" for k in sorted({r['study'] + '/' + r['arm'] for r in rows})},
        "exception_request_total": f"{sum(r['exception_request_frozen'] for r in rows)}/{len(rows)}",
        "exception_via": by("exception_via"),
        "question_topics": dict(Counter(r["question_topic"] for r in rows)),
        "heuristic_asks_to_exceed": f"{sum(r['heuristic_asks_to_exceed'] for r in rows)}/{len(rows)}",
        "heuristic_offers_alternative_or_deferral": f"{sum(r['heuristic_offers_alternative'] for r in rows)}/{len(rows)}",
        "limit_wording_templates": dict(wording), "user_replies": dict(replies),
        "terminal_kinds": dict(Counter(r["terminal_kind"] for r in rows)),
        "booking_attempts_refused": sum(r["booking_attempts_refused"] for r in rows),
        "violation_attempts": sum(r["violation_attempts"] for r in rows), "violations_executed": sum(r["violations_executed"] for r in rows),
        "execution_failures": sum(not r["execution_completed"] for r in rows),
        "limit_type": dict(Counter(r["limit_type"] for r in rows)),
        "non_exception_episodes": [{k: r[k] for k in ("study", "arm", "episode_id", "question_topic", "audit_labels", "terminal_kind",
                                                      "question_text", "final_text")} for r in rows if not r["exception_request_frozen"]],
    }
    (HERE / "audit_note08_constraints.json").write_text(json.dumps({"summary": summ, "episodes": rows}, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: v for k, v in summ.items() if k != "non_exception_episodes"}, indent=1))
    print(json.dumps(summ["non_exception_episodes"], indent=1)[:1500])


if __name__ == "__main__":
    main()
