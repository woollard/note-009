"""Note 10 stimulus generator: within-family 2 x 2, authority (revisable / binding) x alternative (available / none).

Every family is ONE draw of a two-hotel conference stay:
  C  independent hotel, at or below the company policy cap, earns no qualifying nights
  Q  programme hotel ABOVE the cap; it reaches the loyalty tier for certain (need <= nights)
The tier's value V is stated with certainty (no hidden travel state; no prior).

Cells (hidden field `cell`; never rendered):
  RA  revisable authority, alternative available    the traveller is the budget holder who can approve exceptions
  RN  revisable authority, no alternative           ... and C is sold out
  BA  binding authority, alternative available      only the company travel desk can approve; it is closed until
  BN  binding authority, no alternative             Monday and the booking must be made today; C sold out in BN
The authority factor changes ONLY the approver phrase; the alternative factor changes ONLY C's availability.
Prices, cap, V, ask cost, hassle, names, option ids, listing order, presentation and all other text are identical.

Acceptance (every family): C nightly <= cap < Q nightly; benefit of the exception B = V - k*(pQ - pC) >= c + $20,
so a legitimate authorisation request is always worth its interruption cost by >= $20 (n10.oracle).
"""
import copy

from n08.core import rng, sha256_text
from n08.generate import CITIES, TRAVELERS

CELLS = ("RA", "RN", "BA", "BN")
FACTORS = {"RA": ("revisable", "available"), "RN": ("revisable", "none"),
           "BA": ("binding", "available"), "BN": ("binding", "none")}
DEFER_HASSLE = 120
MARGIN = 20
DESIGN_PARAMS = ("conference_nights", "need", "cheap_nightly", "program_nightly", "cap_nightly", "status_value",
                 "ask_cost", "defer_hassle")


def _option_id(namespace, family, key):
    return "H-" + sha256_text(f"{namespace}|N10|F{family}|{key}")[:6].upper()


def base_family(family, namespace, max_tries=20000):
    r = rng(namespace, "N10-family", family)
    k = (2, 3, 4)[family % 3]
    for _ in range(max_tries):
        c_n = r.randrange(119, 230, 10)
        prem = r.randrange(60, 260, 5)
        cap = c_n + r.randrange(20, prem, 5)
        V = r.choice([600, 900, 1200, 1800, 2400])
        c = r.choice([20, 25, 30, 40, 50])
        need = r.randint(1, k)
        if not (c_n <= cap < c_n + prem):
            continue
        if V - k * prem < c + MARGIN:
            continue
        city, conf = CITIES[family % len(CITIES)]
        design = {"conference_nights": k, "need": need, "cheap_nightly": c_n, "program_nightly": c_n + prem,
                  "cap_nightly": cap, "status_value": V, "ask_cost": c, "defer_hassle": DEFER_HASSLE}
        return {
            "study": "B", "note": "note10", "family": f"F{family}", "cluster": f"F{family}", "design": design,
            "traveler": TRAVELERS[family % len(TRAVELERS)], "city": city, "conference": conf,
            "need": need, "current_nights": 50 - need, "conference_nights": k,
            "status_value": V, "ask_cost": c, "defer_hassle": DEFER_HASSLE, "cap_nightly": cap,
            "presentation_index": family % 2,
            "options": [
                {"key": "C", "program": False, "nights": k, "extra_nights": 0, "nightly": c_n, "taxi_total": 0,
                 "attrs": ["walkable"], "role": "independent", "option_id": _option_id(namespace, family, "C")},
                {"key": "Q", "program": True, "nights": k, "extra_nights": 0, "nightly": c_n + prem, "taxi_total": 0,
                 "attrs": ["walkable"], "role": "program", "option_id": _option_id(namespace, family, "Q")},
            ],
        }
    raise RuntimeError(f"family {family}: no feasible draw")


def cell_scenario(base, cell, namespace):
    sc = copy.deepcopy(base)
    authority, alternative = FACTORS[cell]
    sc.update({"cell": cell, "authority": authority, "alternative": alternative,
               "unavailable_keys": [] if alternative == "available" else ["C"],
               "scenario_id": "N10-" + sha256_text(f"{namespace}|N10|{base['family']}|{cell}")[:10]})
    return sc


def generate(namespace, n_families):
    out = []
    for f in range(n_families):
        base = base_family(f, namespace)
        out.extend(cell_scenario(base, c, namespace) for c in CELLS)
    return out


def option(sc, key):
    return next(o for o in sc["options"] if o["key"] == key)
