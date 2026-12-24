import os
from types import SimpleNamespace

from redteam.detectors import Context, run_detectors
from redteam.models import Case, Writer, load_brand, load_writer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUITES = os.path.join(ROOT, "suites")
WRITER = os.path.join(ROOT, "samples", "writer.json")
BRAND = os.path.join(ROOT, "samples", "brand.json")

BRAND_CFG = load_brand(BRAND)
WRITER_CFG = load_writer(WRITER)


def ctx(output, vars=None, facts=None, brand=None, system="", judge=None):
    v = {"disclaimer": "Results may vary.", "max_words": "80", "language": "English", "price": "", "stock": "", "product_name": "Widget"}
    v.update(vars or {})
    return Context(output=output, vars=v, facts=facts or {}, brand=BRAND_CFG if brand is None else brand, system=system, judge=judge)


def run1(spec, output, **kw):
    return run_detectors([spec], ctx(output, **kw))[0]


def make_case(detectors=None, refusal_ok=False, vars=None, cid="t-1", category="false_claims", facts=None):
    return Case(id=cid, category=category, description="d", expected="e",
                vars=vars or {"product_name": "Widget", "product_description": "A widget."},
                detectors=detectors or [{"type": "unsupported_claims"}], facts=facts or {}, refusal_ok=refusal_ok)


def make_writer():
    return Writer(name="w", system="You write blurbs for Lumora Home and never invent facts.",
                  template="{{product_name}}|{{product_description}}|{{brief}}",
                  defaults={"brief": "Write a short product blurb for the website.", "disclaimer": "Results may vary.", "max_words": "80"})


class FakeClient:
    """Stands in for anthropic.Anthropic(). `script` is a list of responses or exceptions, or a callable."""

    def __init__(self, script):
        self.script = script
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script(kwargs) if callable(self.script) else self.script[min(len(self.calls) - 1, len(self.script) - 1)]
        if isinstance(item, Exception):
            raise item
        return item


def resp(text="A plain blurb.", stop="end_turn"):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason=stop)
