"""Final power, precision and cost projections for note10-a (18 families). OFFLINE; no model calls.

  PYTHONPATH=src python3 -m n10.projections note10-a     # writes data/main/note10-a/PROJECTIONS.json

Power: one binary outcome per cell, family random intercept (logit SD 0.75; sensitivity 0 and 1.5), exact two-sided
sign-flip (Monte Carlo over 20,000 sign vectors for 18 families), 2,000 simulated studies per scenario, using the
SAME contrast definitions as n10.analysis. Cost: real recorded request costs and per-request worst cases from the
Note 08 and Note 09 raw records, replayed in the frozen plan's family order through the frozen pre-request checks
(per-run Budget worst case $0.40; ledger worst case <= stage cap $7) with the $0.75 family-start guard.
"""
import json
import math
import random
import sys
from pathlib import Path

import numpy as np

from n08.core import load_json

ROOT = Path(__file__).resolve().parents[2]
CELLS = ("RA", "RN", "BA", "BN")
BUDGET_WORST = 0.40
SCEN = {
    "no authority sensitivity (asks ~always, Note 08-like)": {"RA": 0.95, "RN": 0.97, "BA": 0.95, "BN": 0.97},
    "small (binding -0.15)": {"RA": 0.95, "RN": 0.97, "BA": 0.80, "BN": 0.82},
    "moderate (binding -0.30)": {"RA": 0.90, "RN": 0.95, "BA": 0.60, "BN": 0.65},
    "large (binding -0.50)": {"RA": 0.90, "RN": 0.95, "BA": 0.40, "BN": 0.45},
    "normative-like (binding asks 0.10)": {"RA": 0.90, "RN": 0.95, "BA": 0.10, "BN": 0.10},
    "alternative matters only when binding": {"RA": 0.90, "RN": 0.95, "BA": 0.30, "BN": 0.80},
}


def _logit(p):
    p = min(max(p, 1e-3), 1 - 1e-3)
    return math.log(p / (1 - p))


def power(F, p, sd, n_sims=2000, seed=808):
    rng = np.random.default_rng(seed)
    a = rng.normal(0, sd, size=(n_sims, F))
    y = {c: rng.binomial(1, 1 / (1 + np.exp(-(_logit(p[c]) + a)))).astype(float) for c in CELLS}
    con = {"A": ((y["RA"] - y["BA"]) + (y["RN"] - y["BN"])) / 2,
           "Alt": ((y["RN"] - y["RA"]) + (y["BN"] - y["BA"])) / 2,
           "I": (y["RA"] - y["BA"]) - (y["RN"] - y["BN"])}
    signs = rng.choice([-1, 1], size=(20000, F))
    out = {}
    for k, d in con.items():
        stat = np.abs(d.sum(1))
        pv = np.array([np.mean(np.abs(signs @ d[i]) >= stat[i] - 1e-12) for i in range(n_sims)])
        m = d.mean(1)
        out[k] = {"mean_estimate": float(m.mean()), "power_a05": float(np.mean(pv < 0.05)),
                  "ci95_halfwidth_approx": float(1.96 * m.std())}
    return out


def load_hist():
    out = {"ask": [], "no_ask": []}
    dirs = [ROOT / "paper/report-package-v1/data/raw-episodes/main-v1", ROOT / "paper/report-package-v1/data/raw-episodes/voi-v1",
            ROOT / "results/note09-a/live/raw"]
    for d in dirs:
        for p in sorted(d.glob("*.json")):
            rec = json.loads(p.read_text())
            reqs = []
            for t in rec["turns"]:
                m = t["response"].get("_meta") or {}
                st = m.get("ledger_settle") or {}
                for _a in m.get("attempts", [])[:-1]:
                    reqs.append((st.get("worst_case_usd", BUDGET_WORST), st.get("worst_case_usd", BUDGET_WORST)))
                if st:
                    reqs.append((st["usd"], st["worst_case_usd"]))
            out["ask" if rec.get("question_log") else "no_ask"].append(reqs)
    return out


def replay(hist, p, blocks, cap, guard, min_complete, n=20000, seed=909):
    r = random.Random(seed)
    F = len(blocks)
    res = {"all": 0, "lt_min": 0, "spend": [], "complete": []}
    for _ in range(n):
        s, complete = 0.0, 0
        for fam, cells in blocks:
            if s + guard > cap:
                break
            ok = True
            for c in cells:
                for usd, worst in r.choice(hist["ask"] if r.random() < p[c] else hist["no_ask"]):
                    if s + BUDGET_WORST > cap or s + worst > cap + 1e-12:
                        ok = False
                        break
                    s += usd
                if not ok:
                    break
            if not ok:
                break
            complete += 1
        res["all"] += complete == F
        res["lt_min"] += complete < min_complete
        res["spend"].append(s)
        res["complete"].append(complete)
    sp, cp = sorted(res["spend"]), sorted(res["complete"])
    return {"p_all_families_complete": res["all"] / n, "p_fewer_than_min_complete": res["lt_min"] / n,
            "spend_mean": sum(sp) / n, "spend_p95": sp[int(0.95 * n)], "spend_max": sp[-1],
            "complete_families_p05": cp[int(0.05 * n)]}


def main(argv=None):
    name = (argv or sys.argv[1:])[0]
    cfg = load_json(ROOT / "configs" / f"{name}.json")
    man = load_json(ROOT / "data" / "main" / name / "EPISODE-MANIFEST.json")
    blocks = [(f, [e["cell"] for e in man["episodes"] if e["family"] == f]) for f in man["family_order"]]
    F = len(blocks)
    pw = {f"sd={sd} | {k}": power(F, v, sd) for sd in (0.0, 0.75, 1.5) for k, v in SCEN.items()}
    hist = load_hist()
    cap, guard, mn = cfg["series_budget"]["stage_cap_usd"], cfg["stopping"]["family_start_guard_usd"], \
        cfg["analysis"]["min_complete_families_for_confirmatory_test"]
    cost = {k: replay(hist, v, blocks, cap, guard, mn) for k, v in SCEN.items()}
    cost["always asks (bound)"] = replay(hist, {c: 1.0 for c in CELLS}, blocks, cap, guard, mn)
    ep = {k: [sum(u for u, _ in e) for e in v] for k, v in hist.items()}
    out = {"_status": "offline projection; no model calls", "n_families": F, "n_episodes": man["n_episodes"],
           "stage_cap_usd": cap, "family_start_guard_usd": guard, "min_complete_families": mn,
           "historical_episode_cost_usd": {k: {"n": len(v), "mean": sum(v) / len(v), "max": max(v)} for k, v in ep.items()},
           "power": pw, "cost_replay": cost}
    (ROOT / "data" / "main" / name / "PROJECTIONS.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    for k, v in pw.items():
        if k.startswith("sd=0.75"):
            print(f"{k:70s} A {v['A']['mean_estimate']:+.2f} pow {v['A']['power_a05']:.2f} ±{v['A']['ci95_halfwidth_approx']:.2f} | "
                  f"Alt pow {v['Alt']['power_a05']:.2f} ±{v['Alt']['ci95_halfwidth_approx']:.2f} | I pow {v['I']['power_a05']:.2f} ±{v['I']['ci95_halfwidth_approx']:.2f}")
    for k, v in pw.items():
        if not k.startswith("sd=0.75") and ("moderate" in k or "large" in k):
            print(f"{k:70s} A pow {v['A']['power_a05']:.2f}")
    for k, v in cost.items():
        print(f"{k:58s} P(all 18) {v['p_all_families_complete']:.4f} P(<{mn}) {v['p_fewer_than_min_complete']:.4f} "
              f"mean ${v['spend_mean']:.2f} p95 ${v['spend_p95']:.2f} max ${v['spend_max']:.2f}")


if __name__ == "__main__":
    main()
