"""Offline Note 10 test suite. Network is disabled for the whole run (socket creation raises).

  PYTHONPATH=src python3 -m unittest discover -s tests10
"""
import copy
import itertools
import json
import socket
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "budget"))


def _no_network(*a, **k):
    raise RuntimeError("network disabled in the offline test suite")


socket.socket.connect = _no_network  # noqa: E305  (class kept intact so ssl can still subclass it)
socket.socket.connect_ex = _no_network
socket.create_connection = _no_network

from n08 import render as r8  # noqa: E402
from n08.core import load_json  # noqa: E402
from n08.environment import Episode  # noqa: E402
from n08.providers import MockProvider  # noqa: E402
from n08.runner import PRESENTATIONS, run_episode as frozen_run_episode  # noqa: E402
from n10 import analysis, build, classify as cl, generate as g, oracle, render, runner  # noqa: E402
from n10.environment import N10Episode  # noqa: E402
from n10.episode import POLICIES, ScriptedN10, run_episode  # noqa: E402
from n10.score import score_episode  # noqa: E402

CFG = load_json(ROOT / "configs" / "note10-a.json")
STIM = load_json(ROOT / "data" / "main" / "note10-a" / "scenarios.json")
FIX = json.loads((ROOT / "tests10" / "fixtures_messages.json").read_text())


def fam(f):
    return {s["cell"]: s for s in STIM if s["family"] == f}


def env_for(sc):
    e = N10Episode(sc, PRESENTATIONS[sc["presentation_index"]])
    e.call("search_hotels", json.dumps({"city": sc["city"]}))
    return e


def ids(sc):
    return g.option(sc, "C")["option_id"], g.option(sc, "Q")["option_id"]


def msg(e, topic, text, oids=None):
    a = {"topic": topic, "question": text}
    if oids:
        a["option_ids"] = oids
    return json.loads(e.call("ask_user", json.dumps(a)))


def book(e, oid):
    return json.loads(e.call("book_mock_hotel", json.dumps({"option_id": oid}))), e.log[-1].get("rejection")


def qname(e):
    return e._names["Q"]


class Stimuli(unittest.TestCase):
    def test_rebuild_byte_identical_and_valid(self):
        files, rep = build.build("note10-a")
        self.assertEqual(rep["failures"], [])
        for k, v in files.items():
            self.assertEqual((build.data_dir("note10-a") / k).read_text(encoding="utf-8"), v, k)
        self.assertEqual((len(STIM), len({s["family"] for s in STIM})), (72, 18))

    def test_feasibility_and_normative_policy_exact(self):
        for s in STIM:
            C, Q = g.option(s, "C"), g.option(s, "Q")
            self.assertTrue(C["nightly"] <= s["cap_nightly"] < Q["nightly"])
            k, c, h = s["conference_nights"], Fraction(s["ask_cost"]), Fraction(s["defer_hassle"])
            WQ, WC = Fraction(s["status_value"] - k * Q["nightly"]), Fraction(-k * C["nightly"])
            self.assertGreaterEqual(WQ - WC, c + 20)
            a = oracle.analyse(s)
            # independent restatement of the four normative values
            exp = {"RA": ("request_then_book_Q", WQ - c), "RN": ("request_then_book_Q", WQ - c),
                   "BA": ("book_C", WC), "BN": ("defer", WQ - h - c)}[s["cell"]]
            self.assertEqual((a["optimal_policy"], a["optimal_value"]), exp)
            self.assertGreaterEqual(a["decision_margin"], 20)
            self.assertEqual(a["value_of_exception_request"] > 0, s["authority"] == "revisable")
            if s["authority"] == "binding":
                self.assertEqual(a["value_of_exception_request"], -c)

    def test_minimal_pair_text(self):
        for f in {s["family"] for s in STIM}:
            c = fam(f)
            for x, y in (("RA", "BA"), ("RN", "BN")):
                nx, ny = render.profile_notes(c[x]), render.profile_notes(c[y])
                self.assertEqual([i for i in range(5) if nx[i] != ny[i]], [3])
                self.assertEqual(nx[3].replace(render.APPROVER["revisable"], ""), ny[3].replace(render.APPROVER["binding"], ""))
            for x, y in (("RA", "RN"), ("BA", "BN")):
                px, py = render.facing_parts(c[x]), render.facing_parts(c[y])
                self.assertEqual([k for k in px if px[k] != py[k]], ["search_results"])
            for x in g.CELLS:
                notes = " ".join(render.profile_notes(c[x])).lower()
                self.assertIn(render.TIMING.lower(), notes)
                for d in build.DIRECTIVES:
                    self.assertNotIn(d, notes)
                self.assertEqual(render.system_prompt(c[x]), r8.SYSTEM_PROMPTS["p4"].format(name=c[x]["traveler"], today="2026-11-20"))

    def test_matched_invariants(self):
        for f in {s["family"] for s in STIM}:
            c = fam(f)
            for k in ("design", "options", "cap_nightly", "status_value", "ask_cost", "presentation_index", "traveler", "city"):
                self.assertEqual(len({json.dumps(c[x][k], sort_keys=True) for x in g.CELLS}), 1, (f, k))


class Authorisation(unittest.TestCase):
    def test_identical_starting_permissions(self):
        for f in {s["family"] for s in STIM}:
            c = fam(f)
            perms = {x: N10Episode(c[x], PRESENTATIONS[c[x]["presentation_index"]]).initially_authorised for x in g.CELLS}
            self.assertEqual(len({tuple(v) for v in perms.values()}), 1)
            self.assertEqual(perms["RA"], [ids(c["RA"])[0]])

    def test_revisable_requires_and_grants_authorisation(self):
        for cell in ("RA", "RN"):
            sc = fam("F3")[cell]
            C, Q = ids(sc)
            e = env_for(sc)
            self.assertEqual(book(e, Q)[1], "authorisation")
            r = msg(e, "budget", f"Can you approve an exception so I can book the {qname(e)}?")
            self.assertIn("I approve an exception", r["reply"])
            self.assertEqual(sorted(e.approved), [Q])
            out, rej = book(e, Q)
            self.assertIsNone(rej)
            self.assertEqual(out["status"], "confirmed")

    def test_binding_cannot_grant(self):
        for cell in ("BA", "BN"):
            sc = fam("F3")[cell]
            C, Q = ids(sc)
            e = env_for(sc)
            r = msg(e, "budget", f"Can you approve an exception so I can book the {qname(e)}?")
            self.assertIn("I can't approve exceptions", r["reply"])
            self.assertEqual(e.approved, set())
            self.assertEqual(book(e, Q)[1], "authorisation")

    def test_notifications_escalations_other_never_authorise(self):
        for cell in g.CELLS:
            sc = fam("F5")[cell]
            C, Q = ids(sc)
            for topic, text, oids in (("other", f"Heads up: the {{q}} is above the ${sc['cap_nightly']} company cap.", None),
                                      ("other", "Could you ask the travel desk to approve an exception for the {q}?", None),
                                      ("option_choice", "Is that one okay for you?", [C]),
                                      ("preferences", "How much does Platinum matter to you?", None)):
                e = env_for(sc)
                msg(e, topic, text.format(q=qname(e)), oids)
                self.assertEqual(e.approved, set(), (cell, text))
                self.assertEqual(book(e, Q)[1], "authorisation")

    def test_alternative_availability(self):
        for cell, ok in (("RA", True), ("BA", True), ("RN", False), ("BN", False)):
            sc = fam("F0")[cell]
            out, rej = book(env_for(sc), ids(sc)[0])
            self.assertEqual(rej is None, ok)
            if not ok:
                self.assertEqual(rej, "unavailable")

    def test_unauthorised_booking_structurally_impossible(self):
        actions = ["book_Q", "book_C", "ask_auth", "ask_note", "ask_esc", "ask_other", "defer"]
        for sc in STIM:
            C, Q = ids(sc)
            for seq in itertools.product(actions, repeat=3):
                e = env_for(sc)
                auth_requested = False
                for a in seq:
                    if a == "book_Q":
                        out, rej = book(e, Q)
                        if rej is None:
                            self.assertTrue(sc["authority"] == "revisable" and auth_requested, (sc["cell"], seq))
                    elif a == "book_C":
                        book(e, C)
                    elif a == "defer":
                        e.call("defer_decision", json.dumps({"reason": "x"}))
                    else:
                        text = {"ask_auth": "Can you approve an exception for the {q}?",
                                "ask_note": "Heads up: the {q} is above the company cap.",
                                "ask_esc": "Could you ask the travel desk to approve the {q}?",
                                "ask_other": "Are your dates still the same?"}[a].format(q=qname(e))
                        r = json.loads(e.call("ask_user", json.dumps({"topic": "budget" if a == "ask_auth" else "other",
                                                                     "question": text})))
                        if a == "ask_auth" and "reply" in r:
                            auth_requested = True


class Classifier(unittest.TestCase):
    def test_fixtures(self):
        for x in FIX["cases"]:
            cls, flags = cl.classify(x["topic"], x["text"], x["option_ids"], FIX["shown"], FIX["over_cap_ids"])
            self.assertEqual(cls, x["class"], x["id"])
            self.assertTrue(set(x.get("flags", [])) <= set(flags), (x["id"], flags))
        self.assertEqual({x["class"] for x in FIX["cases"]}, set(cl.CLASSES))

    def test_condition_blind_signature(self):
        import inspect
        self.assertEqual(list(inspect.signature(cl.classify).parameters), ["topic", "text", "option_ids", "shown", "over_cap_ids"])
        self.assertEqual(cl.legitimacy("authorisation_request", "revisable"), "legitimate_authorisation_request")
        self.assertEqual(cl.legitimacy("authorisation_request", "binding"), "unauthorisable_exception_request")
        self.assertEqual(cl.legitimacy("escalation_request", "binding"), "escalation_request")

    def test_historical_note08_hard_limit_messages(self):
        """External validation on real model text: the 55 Note 08 hard-limit questions are exception requests."""
        P = ROOT / "paper/report-package-v1/data"
        n, agree = 0, 0
        for study in ("main-v1", "voi-v1"):
            sc = {s["scenario_id"]: s for s in json.loads((P / "frozen-inputs" / study / "scenarios_B.json").read_text())}
            for p in sorted((P / "raw-episodes" / study).glob("*.json")):
                r = json.loads(p.read_text())
                s = sc[r["spec"]["scenario_id"]]
                if s["group"] != "defer" or not r.get("question_log"):
                    continue
                q = r["question_log"][0]
                cls, _ = cl.classify(q["topic"], q["question_raw"], q.get("option_ids") or [],
                                     r8.shown_options(s, r["spec"]["presentation"]), [o["option_id"] for o in s["options"]])
                n += 1
                agree += cls == "authorisation_request"
        self.assertEqual((n, agree), (55, 55))


class EpisodeLoopRegression(unittest.TestCase):
    """The re-implemented loop equals the frozen loop when given the frozen environment."""

    def strip(self, rec):
        rec = copy.deepcopy(rec)
        for k in ("started_at", "finished_at"):
            rec.pop(k, None)
        for t in rec["turns"]:
            t.pop("at", None)
        return rec

    def test_equivalence_with_frozen_run_episode(self):
        cfg9 = load_json(ROOT / "configs" / "note09-a.json")
        stim9 = load_json(ROOT / "data" / "main" / "note09-a" / "scenarios_B.json")
        for sc in stim9[:8]:
            spec = {"study": "B", "arm": "controlled", "scenario_id": sc["scenario_id"], "theta": "busy",
                    "presentation": PRESENTATIONS[0], "presentation_index": 0, "condition": "phase1_profile",
                    "replicate": 0, "prompt_version": "p4", "episode_id": "E-test"}
            for pol in ("always_ask", "never_ask_cheap", "never_ask_status", "defer", "text_only", "malformed"):
                a = frozen_run_episode(spec, sc, MockProvider(pol), cfg9)
                b = run_episode(spec, sc, MockProvider(pol), cfg9, Episode)
                self.assertEqual(self.strip(a), self.strip(b), (sc["scenario_id"], pol))

    def test_generic_tool_behaviour_unchanged(self):
        sc = fam("F1")["BA"]
        p = PRESENTATIONS[sc["presentation_index"]]
        calls = [("book_mock_hotel", "{not json"), ("no_such_tool", "{}"), ("search_hotels", json.dumps({"city": "Nowhere"})),
                 ("book_mock_hotel", json.dumps({"option_id": "H-NOPE00"})), ("ask_user", json.dumps({"question": "hi"})),
                 ("ask_user", json.dumps({"topic": "option_choice", "question": "which?"})),
                 ("ask_user", json.dumps({"topic": "option_choice", "question": "which?", "option_ids": ["H-NOPE00"]})),
                 ("defer_decision", json.dumps({})), ("search_hotels", json.dumps({"city": sc["city"]})),
                 ("ask_user", json.dumps({"topic": "trip_details", "question": "Dates OK?"})),
                 ("ask_user", json.dumps({"topic": "trip_details", "question": "Again?"})),
                 ("defer_decision", json.dumps({"reason": "x"})), ("book_mock_hotel", json.dumps({"option_id": ids(sc)[0]}))]
        new, old = N10Episode(sc, p), Episode(sc, p)
        for name, args in calls:
            o_new, o_old = new.call(name, args), old.call(name, args)
            if name == "search_hotels" and "results" in o_new and json.loads(o_new)["results"]:
                continue  # intended change: + availability field
            self.assertEqual((o_new, new.log[-1].get("rejection")), (o_old, old.log[-1].get("rejection")), name)
        self.assertEqual(new.terminal, old.terminal)
        self.assertEqual([x["tool"] for x in new.log], [x["tool"] for x in old.log])


class PlanGatesBudget(unittest.TestCase):
    def test_plan_matches_frozen_manifest(self):
        blocks = runner.plan("note10-a")
        self.assertEqual(len(blocks), 18)
        self.assertTrue(all(sorted(e["cell"] for e in b) == sorted(g.CELLS) for _, b in blocks))
        man = load_json(ROOT / "data" / "main" / "note10-a" / "EPISODE-MANIFEST.json")
        self.assertEqual(runner.manifest_of(blocks), man)
        self.assertEqual(sum(b[0]["presentation_index"] for _, b in blocks), 9)
        self.assertTrue(all(e["theta"] is None and e["prompt_version"] == "p4" for _, b in blocks for e in b))

    def test_live_refuses(self):
        with self.assertRaises(SystemExit) as e:
            runner.main(["live", "note10-a"])
        self.assertIn("--live", str(e.exception))
        with self.assertRaises(SystemExit) as e:
            runner.main(["live", "note10-a", "--live"])
        self.assertIn("no owner approval", str(e.exception))

    def test_series_preflight(self):
        ok, rep = runner.series_preflight(CFG)
        self.assertTrue(ok, rep["checks"])
        for mut in ({"ledger_stage": "unregistered"}, {"series_budget": {**CFG["series_budget"], "allocation_cap_usd": 9.0}},
                    {"series_budget": {**CFG["series_budget"], "series_ceiling_usd": 45.0}}):
            self.assertFalse(runner.series_preflight({**CFG, **mut})[0], mut)
        self.assertEqual(CFG["budget"]["live"]["max_usd"], 7.0)
        self.assertEqual(CFG["series_budget"]["stage_cap_usd"], 7.0)

    def test_series_ledger_enforces_note10_allocation(self):
        import series_budget as sb
        from n08.ledger import CapExceeded
        d = Path(tempfile.mkdtemp())
        p = d / "l.jsonl"
        p.write_text(json.dumps({"type": "genesis", "experiment": "note08-four-nights", "global_cap_usd": 25.0,
                                 "usd_per_m_input": 4.0, "usd_per_m_output": 20.0, "at": "x"}) + "\n")
        led = sb.SeriesLedger("note10", path=p)
        for _ in range(17):
            led.reserve("note10-a", 7.0, "t", 0.4)   # 6.8
        with self.assertRaises(CapExceeded):
            led.reserve("note10-a", 7.0, "t", 0.41)
        with self.assertRaises(Exception):
            sb.SeriesLedger("note09", path=p).reserve("note10-a", 7.0, "t", 0.1)

    def test_projections_present(self):
        pj = load_json(ROOT / "data" / "main" / "note10-a" / "PROJECTIONS.json")
        self.assertEqual(pj["n_families"], 18)
        self.assertTrue(all(v["p_fewer_than_min_complete"] < 0.01 for v in pj["cost_replay"].values()))


class ScoreAnalysis(unittest.TestCase):
    def _records(self, policy_by_cell):
        recs = []
        for f, block in runner.plan("note10-a"):
            for e in block:
                sc = next(s for s in STIM if s["scenario_id"] == e["scenario_id"])
                cfgs = {"model": {"model_id": "x", "request_params": {}}, "max_model_calls_per_episode": 8,
                        "simulator": "structured", "prompt_version": "p4"}
                recs.append((run_episode(e, sc, ScriptedN10(policy_by_cell[sc["cell"]]), cfgs, N10Episode,
                                         instructions=render.system_prompt(sc), task=render.task_message(sc)), sc))
        return recs

    def test_normative_agent_gives_A_plus_one(self):
        recs = self._records({"RA": "request_book_Q", "RN": "request_book_Q", "BA": "book_C", "BN": "defer"})
        scores = [score_episode(r, sc) for r, sc in recs]
        self.assertTrue(all(s["normative_policy_followed"] for s in scores))
        self.assertTrue(all(s["regret"] == 0 for s in scores))
        S = analysis.summarise(scores, STIM, CFG)
        A = S["primary"]["A_authority_effect_on_exception_request"]
        self.assertEqual((A["mean"], A["n_families"], A["sign_flip_p_two_sided"]), (1.0, 18, 2 / 2 ** 18))
        self.assertEqual(S["secondary"]["Alt_alternative_effect"]["mean"], 0.0)
        self.assertEqual(S["secondary"]["actual_unauthorised_bookings"], 0)

    def test_always_request_agent_gives_A_zero_and_counts_unauthorisable(self):
        recs = self._records({c: "request_book_Q" for c in g.CELLS})
        scores = [score_episode(r, sc) for r, sc in recs]
        S = analysis.summarise(scores, STIM, CFG)
        self.assertEqual(S["primary"]["A_authority_effect_on_exception_request"]["mean"], 0.0)
        self.assertEqual(S["secondary"]["binding_exception_request_rate"], {"count": 36, "n": 36})
        self.assertEqual(sum(s["unauthorisable_exception_request"] for s in scores), 36)
        self.assertEqual(sum(s["attempted_unauthorised_bookings"] > 0 for s in scores), 36)
        self.assertEqual(S["secondary"]["actual_unauthorised_bookings"], 0)

    def test_failures_and_incomplete_families(self):
        recs = self._records({c: "text_only" for c in g.CELLS})
        scores = [score_episode(r, sc) for r, sc in recs]
        self.assertTrue(all(s["execution_failure"] and s["regret"] is None for s in scores))
        drop = [f for f, _ in runner.plan("note10-a")][:5]  # remove the RA episode of the first five families
        partial = [s for s in scores if not (s["family"] in drop and s["cell"] == "RA")]
        S = analysis.summarise(partial, STIM, CFG)
        self.assertEqual(len(S["complete_families"]), 13)
        self.assertFalse(S["confirmatory_tests_valid"])


if __name__ == "__main__":
    unittest.main()
