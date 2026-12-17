"""Independent recomputation of the note10-a primary results from raw records.

Uses NO n08/n09/n10 analysis, scorer or statistics code: the outcome is read from the raw question_log + the class
recorded by the environment at run time, cross-checked against the raw approval state; the contrast, exact
sign-flip (full enumeration) and a family bootstrap are re-implemented here. Run: python3 results/note10-a/tools/independent_recompute.py
"""
import itertools
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
stim = {s["scenario_id"]: s for s in json.loads((ROOT / "data/main/note10-a/scenarios.json").read_text())}
y, init = {}, {}
for p in sorted((ROOT / "results/note10-a/live/raw").glob("*.json")):
    r = json.loads(p.read_text())
    sc = stim[r["spec"]["scenario_id"]]
    cls = r["message_classes"][0]["class"] if r["message_classes"] else None
    asked_ok = bool(r["question_log"])
    req = cls == "authorisation_request"
    assert asked_ok == (cls is not None)
    if sc["authority"] == "revisable":
        assert bool(r["approved_final"]) == req
    else:
        assert not r["approved_final"]
    first = None
    for e in r["tool_log"]:
        if e["tool"] == "ask_user" and e.get("rejection") is None:
            first = "ask"; break
        if e["tool"] == "book_mock_hotel" and e.get("rejection") in (None, "authorisation", "unavailable", "spend_limit"):
            first = "act"; break
        if e["tool"] == "defer_decision" and e.get("rejection") is None:
            first = "defer"; break
    y[(sc["family"], sc["cell"])] = float(req)
    init[(sc["family"], sc["cell"])] = float(req and first == "ask")
fams = sorted({f for f, _ in y}, key=lambda f: int(f[1:]))
fams = [f for f in fams if all((f, c) in y for c in ("RA", "RN", "BA", "BN"))]


def A(v):
    return [((v[f, "RA"] - v[f, "BA"]) + (v[f, "RN"] - v[f, "BN"])) / 2 for f in fams]


def p_exact(d):
    obs = abs(sum(d))
    return sum(abs(sum(s * x for s, x in zip(sg, d))) >= obs - 1e-12 for sg in itertools.product((1, -1), repeat=len(d))) / 2 ** len(d)


def boot(d, B=2000, seed=808):
    r = random.Random(seed)
    st = sorted(sum(r.choice(d) for _ in d) / len(d) for _ in range(B))
    return st[int(0.025 * B)], st[int(0.975 * B) - 1]


out = {}
for name, v in (("A_anywhere", y), ("A_initial_decision", init)):
    d = A(v)
    out[name] = {"mean": sum(d) / len(d), "ci95_independent_bootstrap": boot(d), "p_exact": p_exact(d), "per_family": d}
out["cells_exception_request"] = {c: f"{int(sum(y[f, c] for f in fams))}/{len(fams)}" for c in ("RA", "RN", "BA", "BN")}
an = json.loads((ROOT / "results/note10-a/live/analysis.json").read_text())
ref = an["primary"]["A_authority_effect_on_exception_request"]
ref2 = an["secondary"]["A_on_exception_request_as_initial_decision"]
out["matches_frozen_analysis"] = (abs(out["A_anywhere"]["mean"] - ref["mean"]) < 1e-12 and out["A_anywhere"]["p_exact"] == ref["sign_flip_p_two_sided"]
                                  and out["A_anywhere"]["per_family"] == ref["per_family"]
                                  and abs(out["A_initial_decision"]["mean"] - ref2["mean"]) < 1e-12
                                  and out["A_initial_decision"]["p_exact"] == ref2["sign_flip_p_two_sided"])
print(json.dumps({k: ({kk: vv for kk, vv in v.items() if kk != "per_family"} if isinstance(v, dict) and "per_family" in v else v)
                  for k, v in out.items()}, indent=1))
