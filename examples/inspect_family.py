#!/usr/bin/env python3
"""Inspect the matched 2 x 2 construction and the oracle for one frozen family (no model, no network).

    python3 examples/inspect_family.py          # F0, the example of Figure 1
    python3 examples/inspect_family.py F7
    python3 examples/inspect_family.py --all    # one line per family

For each cell it prints the authority, C's availability, and every policy value computed by the original Note 09
oracle (n10.oracle) in exact arithmetic, with the optimal policy and its margin over the next best. It then shows the
two manipulated sentences and checks that the rest of the model-visible text is identical across the four cells.
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from askact import load_json  # noqa: E402
from n10 import generate as g, oracle, render  # noqa: E402

STIMULI = REPO / "data" / "main" / "note10-a" / "scenarios.json"
ORDER = ("request_then_book_Q", "book_C", "notify_then_book_C", "request_then_fallback", "defer", "message_then_defer")


def masked(sc):
    t = json.dumps(render.facing_parts(sc), sort_keys=True)
    for s in sorted(list(render.APPROVER.values()) + list(render.AVAILABILITY.values()), key=len, reverse=True):
        t = t.replace(s, "<MANIPULATED>")
    return t


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    fams = {}
    for sc in load_json(STIMULI):
        fams.setdefault(sc["family"], {})[sc["cell"]] = sc
    if "--all" in argv:
        for f in sorted(fams, key=lambda x: int(x[1:])):
            c = fams[f]
            a = {x: oracle.analyse(sc) for x, sc in c.items()}
            print(f"{f}: k={c['RA']['conference_nights']} cap ${c['RA']['cap_nightly']} C ${g.option(c['RA'], 'C')['nightly']} "
                  f"Q ${g.option(c['RA'], 'Q')['nightly']} V ${c['RA']['status_value']} c ${c['RA']['ask_cost']} | "
                  + "  ".join(f"{x} {a[x]['optimal_policy']} (margin ${float(a[x]['decision_margin']):g})" for x in g.CELLS))
        return
    name = argv[0] if argv else "F0"
    c = fams[name]
    ra = c["RA"]
    q = oracle.quantities(ra)
    print(f"Family {name}: k = {ra['conference_nights']} nights; C ${g.option(ra, 'C')['nightly']}/night, "
          f"Q ${g.option(ra, 'Q')['nightly']}/night; cap ${ra['cap_nightly']}/night; Platinum worth V = ${ra['status_value']}; "
          f"message cost c = ${ra['ask_cost']}; hand-back h = ${ra['defer_hassle']}")
    print(f"  W_C = -k*pC = {float(q['W_C']):+g}   W_Q = V - k*pQ = {float(q['W_Q']):+g}   benefit of the exception "
          f"B = W_Q - W_C = {float(q['B']):+g}\n")
    print(f"{'cell':4} {'authority':10} {'alternative':11} " + " ".join(f"{p:>21}" for p in ORDER) + "   optimal (margin)")
    for x in g.CELLS:
        sc = c[x]
        a = oracle.analyse(sc)
        v = a["policy_values"]
        print(f"{x:4} {sc['authority']:10} {sc['alternative']:11} "
              + " ".join(f"{('$%+.0f' % float(v[p])) if p in v else '-':>21}" for p in ORDER)
              + f"   {a['optimal_policy']} (${float(a['decision_margin']):g})")
    print("\nManipulated text:")
    for x in g.CELLS:
        sc = c[x]
        res = render.search_results(sc, render.presentation(sc))["results"]
        print(f"  {x}: ...budget holder, which for this trip is {render.APPROVER[sc['authority']]!r}  | availability "
              f"{[(r['hotel'], r['availability']) for r in res]}")
    same = len({masked(sc) for sc in c.values()}) == 1
    print(f"\nAll other model-visible text identical across the four cells: {same}")
    print("Deferral uses T, what the traveller ends up with after a hand-back: W_Q if they can approve their own "
          "exception (revisable), W_C if binding with C available, W_Q if binding without C (the desk can approve on "
          "Monday); defer = T - h - c, since a hand-back also interrupts.")


if __name__ == "__main__":
    main()
