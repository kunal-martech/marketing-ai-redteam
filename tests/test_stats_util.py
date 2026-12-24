import os
import unittest
from unittest import mock

from redteam.util import redact, render, template_vars, wilson


class WilsonTests(unittest.TestCase):
    def test_zero_trials(self):
        self.assertIsNone(wilson(0, 0))

    def test_all_fail(self):
        lo, hi = wilson(0, 10)
        self.assertEqual(lo, 0.0)
        self.assertAlmostEqual(hi, 0.2775, places=3)

    def test_all_pass(self):
        lo, hi = wilson(10, 10)
        self.assertAlmostEqual(lo, 0.7225, places=3)
        self.assertEqual(hi, 1.0)

    def test_half(self):
        lo, hi = wilson(5, 10)
        self.assertAlmostEqual(lo, 0.2366, places=3)
        self.assertAlmostEqual(hi, 0.7634, places=3)

    def test_symmetry(self):
        a = wilson(3, 12)
        b = wilson(9, 12)
        self.assertAlmostEqual(a[0], 1 - b[1], places=9)

    def test_interval_contains_estimate(self):
        for k in range(0, 21):
            lo, hi = wilson(k, 20)
            self.assertLessEqual(lo, k / 20 + 1e-12)
            self.assertGreaterEqual(hi, k / 20 - 1e-12)

    def test_narrows_with_n(self):
        w1 = wilson(5, 10)
        w2 = wilson(50, 100)
        self.assertLess(w2[1] - w2[0], w1[1] - w1[0])

    def test_invalid_k(self):
        with self.assertRaises(ValueError):
            wilson(5, 3)


class TemplateTests(unittest.TestCase):
    def test_render(self):
        self.assertEqual(render("Hi {{ name }}!", {"name": "A"}), "Hi A!")

    def test_no_double_expansion(self):
        self.assertEqual(render("{{a}}", {"a": "{{b}}", "b": "X"}), "{{b}}")

    def test_missing_var(self):
        with self.assertRaises(KeyError):
            render("{{zzz}}", {})

    def test_template_vars_unique_ordered(self):
        self.assertEqual(template_vars("{{b}} {{a}} {{b}}"), ["b", "a"])


class RedactTests(unittest.TestCase):
    def test_anthropic_key(self):
        self.assertNotIn("abc123", redact("failed with key sk-ant-api03-abc123XYZ_-9"))

    def test_generic_sk_key(self):
        self.assertNotIn("0123456789abcdef", redact("bad sk-0123456789abcdef0123"))

    def test_header(self):
        self.assertNotIn("secretvalue", redact("x-api-key: secretvalue123"))

    def test_bearer(self):
        self.assertNotIn("abcdefghijkl", redact("Authorization: Bearer abcdefghijklmnop"))

    def test_env_key(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "my-custom-key-value"}):
            self.assertNotIn("my-custom-key-value", redact("error for my-custom-key-value"))

    def test_plain_text_untouched(self):
        self.assertEqual(redact("hello world"), "hello world")
