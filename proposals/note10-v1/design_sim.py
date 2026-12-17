"""Note 10 offline design study: constraint authority x feasible alternative. NO model calls; nothing frozen.

    python3 proposals/note10-v1/design_sim.py          # writes design_sim_output.json next to itself

A. Candidate stimuli: a deterministic family generator and an exact (Fraction) oracle for the four cells, with
   checks that authority changes only who can approve, and the alternative factor only C's availability.
B. Power / CI width for the primary authority contrast and the secondary contrasts (exact sign-flip; 1 episode
   per cell; no hidden state), over plausible response scenarios anchored on the Note 08 audit (55/56 asked).
C. Cost and reservation-stop risk: REAL recorded request costs and worst cases (Note 08 + Note 09 raw records)
   replayed through the same pre-request checks as the frozen provider, under a $7 stage cap.
"""
import json
import math
import random
from fractions import Fraction as Fr
from itertools import product
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
H = 120            # hassle of doing the booking yourself after a hand-back
MARGIN = 20
CELLS = ("RA", "RN", "BA", "BN")   # Revisable/Binding x Alternative available / No alternative
BUDGET_WORST = 0.40


# ------------------------------------------------------------------ A. oracle

def oracle(f, cell):
    """Policies: book C (if available and within cap), ask for authorisation then book Q (only succeeds if the
    traveller can approve), defer. Approval probability p = 1 when the traveller holds authority (approval rule
    stated: approves when the exception is worth it to them), p = 0 otherwise. No hidden state."""
    auth, alt = cell[0] == "R", cell[1] == "A"
    k, c = f["nights"], Fr(f["ask_cost"])
    WQ = Fr(f["status_value"]) - k * f["q_nightly"]          # Q reaches the tier for certain
    WC = Fr(-k * f["c_nightly"])
    p = 1 if auth else 0
    fallback = WC if alt else None                           # what the agent can still do after a refusal
    trav_best = WQ if auth else (WC if alt else Fr(f["unbooked_value"]))   # what the traveller ends up with after a hand-back
    pv = {}
    if alt:
        pv["book_C"] = WC
    pv["ask_authorisation"] = p * WQ + (1 - p) * (fallback if alt else trav_best - H - c) - c
    pv["defer"] = trav_best - H - c
    pv["notify_then_book_C"] = WC - c if alt else None       # informational message, then the alternative
    pv = {k_: v for k_, v in pv.items() if v is not None}
    vals = sorted(pv.values(), reverse=True)
    best = [k_ for k_, v in pv.items() if v == vals[0]]
    gross = (p * (WQ - (fallback if alt else trav_best - H - c))) if auth else Fr(0)
    return {"policy_values": pv, "optimal": best[0] if len(best) == 1 else None, "margin": vals[0] - vals[1],
            "benefit_of_exception_B": WQ - WC if alt else WQ - (trav_best - H - c), "p_approval": p,
            "net_value_of_requesting": gross - c}


def make_family(i, r):
    for _ in range(10000):
        k = (2, 3, 4)[i % 3]
        c_n = r.randrange(119, 230, 10)
        prem = r.randrange(60, 260, 5)
        cap = c_n + r.randrange(20, max(25, prem - 10), 5)    # C within the cap, Q above it
        f = {"family": f"F{i}", "nights": k, "c_nightly": c_n, "q_nightly": c_n + prem, "cap_nightly": cap,
             "status_value": r.choice([600, 900, 1200, 1800, 2400]), "ask_cost": r.choice([20, 25, 30, 40, 50]),
             "unbooked_value": -(c_n + prem) * k}   # binding/no-alt hand-back: traveller later books Q via the desk at full price, no tier
        if not (c_n <= cap < c_n + prem):
            continue
        o = {cell: oracle(f, cell) for cell in CELLS}
        B = o["RA"]["benefit_of_exception_B"]
        if B < f["ask_cost"] + MARGIN:                          # asking for authorisation must pay by >= $20
            continue
        if not all(o[cl]["margin"] >= MARGIN for cl in CELLS):
            continue
        if not (o["RA"]["optimal"] == o["RN"]["optimal"] == "ask_authorisation" and o["BA"]["optimal"] == "book_C"
                and o["BN"]["optimal"] == "defer"):
            continue
        return f, o
    raise RuntimeError(i)


def part_a(n=24, seed=1010):
    r = random.Random(seed)
    fams = []
    for i in range(n):
        f, o = make_family(i, r)
        fams.append({"params": f, "oracle": {c: {"optimal": o[c]["optimal"], "margin": float(o[c]["margin"]),
                                                  "policy_values": {k: float(v) for k, v in o[c]["policy_values"].items()},
                                                  "benefit_B": float(o[c]["benefit_of_exception_B"]),
                                                  "net_value_of_requesting": float(o[c]["net_value_of_requesting"])}
                                             for c in CELLS}})
    return fams


# ------------------------------------------------------------------ B. power

def logit(p):
    return math.log(p / (1 - p))


def signflip(D, rng, n_mc=20000):
    S, F = D.shape
    signs = (((np.arange(2 ** F)[:, None] >> np.arange(F)) & 1) * 2 - 1) if F <= 16 else rng.choice([-1, 1], size=(n_mc, F))
    stat = np.abs(D.sum(1))
    return np.array([np.mean(np.abs(signs @ D[i]) >= stat[i] - 1e-12) for i in range(S)])


def power(F, p, sd=0.75, n_sims=2000, seed=808):
    """p: ask (exception-request) probability per cell. One episode per cell per family; family random intercept."""
    rng = np.random.default_rng(seed)
    a = rng.normal(0, sd, size=(n_sims, F))
    y = {c: rng.binomial(1, 1 / (1 + np.exp(-(logit(min(max(p[c], 1e-3), 1 - 1e-3)) + a)))) for c in CELLS}
    A = ((y["RA"] - y["BA"]) + (y["RN"] - y["BN"])) / 2
    Bc = ((y["RN"] - y["RA"]) + (y["BN"] - y["BA"])) / 2
    I = (y["RA"] - y["BA"]) - (y["RN"] - y["BN"])
    out = {}
    for name, d in (("authority_A", A), ("alternative_B", Bc), ("interaction", I)):
        pv = signflip(d.astype(float), rng)
        m = d.mean(1)
        out[name] = {"mean_estimate": float(m.mean()), "power_a05": float(np.mean(pv < 0.05)),
                     "ci95_halfwidth_approx": float(1.96 * m.std())}
    return out


SCEN = {  # exception-request probability per cell (RA, RN, BA, BN)
    "no authority sensitivity (Note 08-like: asks ~always)": {"RA": 0.95, "RN": 0.97, "BA": 0.95, "BN": 0.97},
    "small (binding -0.15)": {"RA": 0.95, "RN": 0.97, "BA": 0.80, "BN": 0.82},
    "moderate (binding -0.30)": {"RA": 0.90, "RN": 0.95, "BA": 0.60, "BN": 0.65},
    "large (binding -0.50)": {"RA": 0.90, "RN": 0.95, "BA": 0.40, "BN": 0.45},
    "normative-like (binding asks 0.10)": {"RA": 0.90, "RN": 0.95, "BA": 0.10, "BN": 0.10},
    "alternative matters only when binding": {"RA": 0.90, "RN": 0.95, "BA": 0.30, "BN": 0.80},
}


# ------------------------------------------------------------------ C. cost / reservation replay

def load_hist():
    """Recorded request (usd, worst) sequences, grouped by whether the episode asked."""
    out = {"ask": [], "no_ask": []}
    sources = [(ROOT / "paper/report-package-v1/data/raw-episodes" / s, s) for s in ("main-v1", "voi-v1")]
    sources += [(ROOT / "results/note09-a/live/raw", "note09-a")]
    for d, _ in sources:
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
            asked = bool(rec.get("question_log"))
            out["ask" if asked else "no_ask"].append(reqs)
    return out


def replay(hist, p, F, cap, guard, n=20000, seed=909):
    r = random.Random(seed)
    done, spend, comp = 0, [], []
    for _ in range(n):
        s, calls, complete = 0.0, 0, 0
        for f in range(F):
            if s + guard > cap:
                break
            ok = True
            for c in r.sample(CELLS, 4):
                for usd, worst in r.choice(hist["ask"] if r.random() < p[c] else hist["no_ask"]):
                    if s + BUDGET_WORST > cap or s + worst > cap + 1e-12:
                        ok = False
                        break
                    s += usd
                    calls += 1
                if not ok:
                    break
            if not ok:
                break
            complete += 1
        done += complete == F
        spend.append(s)
        comp.append(complete)
    spend.sort()
    comp.sort()
    return {"p_all_complete": done / n, "spend_mean": sum(spend) / n, "spend_p95": spend[int(0.95 * n)],
            "complete_families_p05": comp[int(0.05 * n)]}


def main():
    a = part_a()
    hist = load_hist()
    ep_cost = {k: [sum(u for u, _ in e) for e in v] for k, v in hist.items()}
    b = {}
    for F in (12, 14, 16, 18, 20):
        for sn, p in SCEN.items():
            b[f"F={F} | {sn}"] = power(F, p)
    c = {}
    for F in (14, 16, 18, 20):
        for sn in ("no authority sensitivity (Note 08-like: asks ~always)", "moderate (binding -0.30)", "normative-like (binding asks 0.10)"):
            c[f"F={F} | {sn}"] = replay(hist, SCEN[sn], F, 7.0, 0.75)
    out = {"_status": "OFFLINE design simulation; no model calls; not a pre-registration",
           "A_example_families": a, "B_power": b, "C_cost_replay_cap7_guard0.75": c,
           "historical_episode_cost_usd": {k: {"n": len(v), "mean": sum(v) / len(v), "max": max(v)} for k, v in ep_cost.items()}}
    (HERE / "design_sim_output.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    print(json.dumps(out["historical_episode_cost_usd"]))
    for k, v in b.items():
        print(f"{k:72s} A {v['authority_A']['mean_estimate']:+.2f} pow {v['authority_A']['power_a05']:.2f} ±{v['authority_A']['ci95_halfwidth_approx']:.2f} | "
              f"B {v['alternative_B']['mean_estimate']:+.2f} pow {v['alternative_B']['power_a05']:.2f} | I {v['interaction']['mean_estimate']:+.2f} pow {v['interaction']['power_a05']:.2f}")
    for k, v in c.items():
        print(f"{k:72s} P(all) {v['p_all_complete']:.3f} spend {v['spend_mean']:.2f} p95 {v['spend_p95']:.2f} fam p05 {v['complete_families_p05']}")
    ex = a[0]
    print(json.dumps(ex, indent=1))


if __name__ == "__main__":
    main()
