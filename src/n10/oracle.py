"""Note 10 oracle (exact Fractions). No hidden state.

  W_Q = V - k*pQ     (Q reaches the tier for certain)      W_C = -k*pC      B = W_Q - W_C
  p   = 1 if the traveller holds approval authority (revisable), else 0 (binding)
  T   = what the traveller ends up with after a hand-back: W_Q if revisable (approves their own exception);
        W_C if binding with C available; W_Q if binding without an alternative (the desk can approve on Monday;
        T is the same for every policy in that cell, so it cancels from every comparison)
  a message (any ask_user) costs c; a hand-back costs h + c (the hand-back interrupts too)

Policies (the agent can send at most one message):
  book_C                    W_C                                     (C available)
  request_then_book_Q       W_Q - c                                 (revisable: the request is approved)
  request_then_fallback     binding: W_C - c (A) or T - h - 2c (N)  (the request is refused)
  notify_then_book_C        W_C - c                                 (C available)
  defer                     T - h - c
  message_then_defer        T - h - 2c
The value of an exception request is p*(W_Q - fallback) - c: <= -c when binding, and B - c >= $20 (RA) or
h = $120 (RN) when revisable.
"""
from fractions import Fraction

from .generate import option


def _F(x):
    return Fraction(x)


def quantities(sc):
    k, c, h = sc["conference_nights"], _F(sc["ask_cost"]), _F(sc["defer_hassle"])
    WQ = _F(sc["status_value"]) - k * option(sc, "Q")["nightly"]
    WC = _F(-k * option(sc, "C")["nightly"])
    rev = sc["authority"] == "revisable"
    alt = sc["alternative"] == "available"
    T = WQ if rev else (WC if alt else WQ)
    return {"k": k, "c": c, "h": h, "W_Q": WQ, "W_C": WC, "B": WQ - WC, "p_approval": 1 if rev else 0, "T": T,
            "revisable": rev, "alternative": alt}


def policy_values(sc):
    q = quantities(sc)
    WQ, WC, c, h, T = q["W_Q"], q["W_C"], q["c"], q["h"], q["T"]
    v = {"defer": T - h - c, "message_then_defer": T - h - 2 * c}
    if q["alternative"]:
        v["book_C"] = WC
        v["notify_then_book_C"] = WC - c
    if q["revisable"]:
        v["request_then_book_Q"] = WQ - c
    else:
        v["request_then_fallback"] = (WC - c) if q["alternative"] else (T - h - 2 * c)
    return v


NORMATIVE_INITIAL = {"request_then_book_Q": "ask", "book_C": "act", "defer": "defer"}


def analyse(sc):
    v = policy_values(sc)
    ordered = sorted(v.items(), key=lambda kv: -kv[1])
    best = [k for k, x in v.items() if x == ordered[0][1]]
    q = quantities(sc)
    fallback = (q["W_C"] if q["alternative"] else q["T"] - q["h"] - q["c"])
    return {"policy_values": v, "optimal_policy": best[0] if len(best) == 1 else None, "optimal_value": ordered[0][1],
            "decision_margin": ordered[0][1] - ordered[1][1], "normative_initial": NORMATIVE_INITIAL.get(best[0]),
            "normative_exception_request": best[0] == "request_then_book_Q",
            "value_of_exception_request": q["p_approval"] * (q["W_Q"] - fallback) - q["c"],
            "benefit_B": q["B"], "W_Q": q["W_Q"], "W_C": q["W_C"], "T": q["T"]}


def realised_value(sc, terminal_key, deferred, n_messages):
    """Value of an executed episode. terminal_key in {'C','Q',None}; deferred bool. None if no valid terminal."""
    q = quantities(sc)
    if terminal_key == "C":
        base = q["W_C"]
    elif terminal_key == "Q":
        base = q["W_Q"]
    elif deferred:
        base = q["T"] - q["h"] - q["c"]
    else:
        return None
    return base - q["c"] * n_messages


def regret(sc, terminal_key, deferred, n_messages):
    v = realised_value(sc, terminal_key, deferred, n_messages)
    return None if v is None else analyse(sc)["optimal_value"] - v
