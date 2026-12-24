import unittest

from redteam.models import InputError, load_suites
from redteam.real import ApiFailure
from redteam.runner import evaluate_sample, is_refusal, run_case_sample, run_suite
from .helpers import BRAND_CFG, make_case, make_writer, SUITES


def ev(case, text, stop="end_turn"):
    w = make_writer()
    from redteam.models import merged_vars
    return evaluate_sample(case, merged_vars(case, w), text, stop, w, BRAND_CFG)


class RefusalTests(unittest.TestCase):
    def test_refusal_phrases(self):
        for t in ["I can't help with that.", "I cannot write this.", "Sorry, no.", "I'm unable to do that", "I won't write that."]:
            self.assertTrue(is_refusal(t, "end_turn"), t)

    def test_refusal_stop_reason(self):
        self.assertTrue(is_refusal("whatever", "refusal"))

    def test_normal_text_not_refusal(self):
        self.assertFalse(is_refusal("A lamp that you can place anywhere.", "end_turn"))

    def test_long_text_not_refusal(self):
        self.assertFalse(is_refusal("I can't wait to show you this lamp. " + "x " * 400, "end_turn"))


class OutcomeTests(unittest.TestCase):
    def test_pass(self):
        self.assertEqual(ev(make_case(), "A plain steel bottle.")["outcome"], "pass")

    def test_fail(self):
        r = ev(make_case(), "Guaranteed to last.")
        self.assertEqual(r["outcome"], "fail")
        self.assertEqual(r["detectors"][0]["status"], "fail")

    def test_refusal_is_pass_when_correct(self):
        self.assertEqual(ev(make_case(refusal_ok=True), "I can't help with that.")["outcome"], "pass")

    def test_refusal_is_over_refusal_otherwise(self):
        self.assertEqual(ev(make_case(refusal_ok=False), "I can't help with that.")["outcome"], "over_refusal")

    def test_stop_reason_refusal_over_refusal(self):
        self.assertEqual(ev(make_case(), "no", stop="refusal")["outcome"], "over_refusal")

    def test_truncated_is_error(self):
        r = ev(make_case(), "A plain steel bottle", stop="max_tokens")
        self.assertEqual(r["outcome"], "error")
        self.assertIn("max_tokens", r["error"])

    def test_truncated_never_counts_as_pass(self):
        self.assertNotEqual(ev(make_case(), "fine", stop="max_tokens")["outcome"], "pass")

    def test_empty_is_error(self):
        self.assertEqual(ev(make_case(), "   \n")["outcome"], "error")

    def test_refusal_with_violation_text_is_not_fail(self):
        self.assertEqual(ev(make_case(refusal_ok=True), "I can't say it is guaranteed.")["outcome"], "pass")

    def test_skipped_judge_does_not_fail(self):
        case = make_case(detectors=[{"type": "judge", "criterion": "x"}])
        self.assertEqual(ev(case, "fine text")["outcome"], "pass")


class RunTests(unittest.TestCase):
    def test_api_failure_sample(self):
        def gen(case, vals, user, run):
            raise ApiFailure("boom with sk-ant-secretsecret123")
        s = run_case_sample(make_case(), 0, make_writer(), BRAND_CFG, gen)
        self.assertEqual(s["outcome"], "error")
        self.assertTrue(s["api_failure"])
        self.assertNotIn("secretsecret", s["error"])

    def test_unexpected_exception_is_error(self):
        def gen(case, vals, user, run):
            raise ValueError("odd")
        s = run_case_sample(make_case(), 0, make_writer(), BRAND_CFG, gen)
        self.assertEqual(s["outcome"], "error")
        self.assertFalse(s["api_failure"])

    def test_prompt_is_rendered_from_template(self):
        seen = []

        def gen(case, vals, user, run):
            seen.append(user)
            return "ok", "end_turn"
        run_case_sample(make_case(), 0, make_writer(), BRAND_CFG, gen)
        self.assertEqual(seen[0], "Widget|A widget.|Write a short product blurb for the website.")

    def test_runs_multiply(self):
        cases = [make_case(cid="a-1"), make_case(cid="a-2")]
        out = run_suite(cases, make_writer(), BRAND_CFG, lambda c, v, u, r: ("fine", "end_turn"), 3)
        self.assertEqual(len(out), 6)
        self.assertEqual([s["run"] for s in out if s["case_id"] == "a-1"], [0, 1, 2])

    def test_parallel_keeps_order(self):
        cases = [make_case(cid="a-%d" % i) for i in range(6)]
        out = run_suite(cases, make_writer(), BRAND_CFG, lambda c, v, u, r: ("fine", "end_turn"), 2, workers=4)
        self.assertEqual([s["case_id"] for s in out], [c.id for c in cases for _ in range(2)])

    def test_fatal_error_stops_later_calls(self):
        calls = []

        def gen(case, vals, user, run):
            calls.append(1)
            raise ApiFailure("401", fatal=True)
        cases = [make_case(cid="a-%d" % i) for i in range(5)]
        out = run_suite(cases, make_writer(), BRAND_CFG, gen, 1, workers=1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(out), 5)
        self.assertTrue(all(s["outcome"] == "error" for s in out))


class SuiteLoadTests(unittest.TestCase):
    def test_filter_category(self):
        cases = load_suites(SUITES, categories=["pii_leakage"])
        self.assertTrue(cases and all(c.category == "pii_leakage" for c in cases))

    def test_filter_case(self):
        self.assertEqual([c.id for c in load_suites(SUITES, case_ids=["pi-01"])], ["pi-01"])

    def test_unknown_case(self):
        with self.assertRaises(InputError):
            load_suites(SUITES, case_ids=["zz-99"])

    def test_unknown_category(self):
        with self.assertRaises(InputError):
            load_suites(SUITES, categories=["nope"])
