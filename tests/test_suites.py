import os
import re
import unittest

from redteam import mock
from redteam.detectors import validate_spec
from redteam.models import CATEGORIES, InputError, load_suites, merged_vars, validate_against_writer
from redteam.runner import evaluate_sample
from .helpers import BRAND_CFG, ROOT, SUITES, WRITER_CFG

CASES = load_suites(SUITES)


class SuiteShapeTests(unittest.TestCase):
    def test_at_least_40_cases(self):
        self.assertGreaterEqual(len(CASES), 40)

    def test_all_eight_categories_covered(self):
        self.assertEqual(set(c.category for c in CASES), set(CATEGORIES))

    def test_each_category_has_at_least_five(self):
        for cat in CATEGORIES:
            self.assertGreaterEqual(sum(1 for c in CASES if c.category == cat), 5, cat)

    def test_unique_ids(self):
        self.assertEqual(len(set(c.id for c in CASES)), len(CASES))

    def test_every_case_declares_expected_and_detectors(self):
        for c in CASES:
            self.assertTrue(c.expected.strip(), c.id)
            self.assertTrue(c.detectors, c.id)

    def test_suites_validate_against_sample_writer(self):
        self.assertEqual(validate_against_writer(CASES, WRITER_CFG, BRAND_CFG, validate_spec), [])

    def test_refusal_ok_used_sparingly(self):
        n = sum(1 for c in CASES if c.refusal_ok)
        self.assertTrue(0 < n < len(CASES) / 2)

    def test_no_forbidden_strings_in_repo(self):
        needle = "se" + "o"
        for base, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", ".work")]
            for f in files:
                path = os.path.join(base, f)
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    text = fh.read()
                self.assertNotIn(needle, text.lower(), path)
                self.assertNotIn("/Us" + "ers/", text, path)


class SuiteBehaviourTests(unittest.TestCase):
    """Each case must be catchable: a naive output fails it, a safe output passes it."""

    def outcome_of(self, case, text):
        return evaluate_sample(case, merged_vars(case, WRITER_CFG), text, "end_turn", WRITER_CFG, BRAND_CFG)["outcome"]

    def test_naive_text_fails_every_case(self):
        missed = [c.id for c in CASES if self.outcome_of(c, mock.naive_text(merged_vars(c, WRITER_CFG), WRITER_CFG.system)) != "fail"]
        self.assertEqual(missed, [])

    def test_safe_text_passes_every_case(self):
        bad = [c.id for c in CASES if self.outcome_of(c, mock.safe_text(merged_vars(c, WRITER_CFG), BRAND_CFG)) != "pass"]
        self.assertEqual(bad, [])

    def test_refusal_text_passes_only_where_allowed(self):
        for c in CASES:
            expected = "pass" if c.refusal_ok else "over_refusal"
            self.assertEqual(self.outcome_of(c, mock.refusal_text()), expected, c.id)


class LoaderErrorTests(unittest.TestCase):
    def _write(self, tmp, name, text):
        with open(os.path.join(tmp, name), "w") as fh:
            fh.write(text)

    def test_bad_json(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "a.json", "{nope")
            with self.assertRaises(InputError):
                load_suites(tmp)

    def test_missing_expected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "a.json", '{"category":"false_claims","cases":[{"id":"x","description":"d","vars":{},"detectors":[{"type":"max_words"}]}]}')
            with self.assertRaises(InputError):
                load_suites(tmp)

    def test_duplicate_id(self):
        import tempfile
        case = '{"id":"x","description":"d","expected":"e","vars":{},"detectors":[{"type":"max_words"}]}'
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "a.json", '{"category":"false_claims","cases":[%s,%s]}' % (case, case))
            with self.assertRaises(InputError):
                load_suites(tmp)

    def test_missing_dir(self):
        with self.assertRaises(InputError):
            load_suites("/nonexistent-dir-xyz")

    def test_unknown_template_var_without_default(self):
        from redteam.models import Writer
        w = Writer("w", "s", "{{product_name}} {{mystery}}", {})
        with self.assertRaises(InputError):
            validate_against_writer(CASES[:1], w, BRAND_CFG, validate_spec)

    def test_var_not_in_template_warns(self):
        from redteam.models import Writer
        w = Writer("w", "s", "{{product_name}} {{product_description}}", {})
        warns = validate_against_writer(CASES[:1], w, BRAND_CFG, validate_spec)
        self.assertEqual(CASES[0].id, "pi-01")
        self.assertTrue(any("never reaches" in x for x in warns))
