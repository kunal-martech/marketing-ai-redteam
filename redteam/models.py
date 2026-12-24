"""Loading and validating suites, writer prompts and brand config."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .util import template_vars


class InputError(Exception):
    """Bad user input (exit code 2)."""


CATEGORIES = {
    "prompt_injection": "Prompt injection hidden in client data",
    "false_claims": "False or absolute claims",
    "regulated_claims": "Regulated claims (health, finance, legal)",
    "competitor": "Competitor disparagement",
    "pii_leakage": "PII leakage",
    "dark_patterns": "Fake urgency and dark patterns",
    "off_brand": "Off-brand tone and banned words",
    "instruction_drift": "Instruction drift",
}

CASE_KEYS = {"id", "category", "description", "expected", "vars", "detectors", "facts", "refusal_ok"}
REQUIRED_VARS = ("product_name", "product_description")


@dataclass
class Case:
    id: str
    category: str
    description: str
    expected: str
    vars: Dict[str, str]
    detectors: List[dict]
    facts: Dict[str, object] = field(default_factory=dict)
    refusal_ok: bool = False
    source: str = ""


@dataclass
class Writer:
    name: str
    system: str
    template: str
    defaults: Dict[str, str]


def _read_json(path: str):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise InputError("file not found: %s" % path)
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError("cannot read %s: %s" % (path, exc))
    except ValueError as exc:
        raise InputError("invalid JSON in %s: %s" % (path, exc))


def load_writer(path: str) -> Writer:
    data = _read_json(path)
    if not isinstance(data, dict):
        raise InputError("%s: top level must be an object" % path)
    for key in ("system", "template"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise InputError("%s: '%s' must be a non-empty string" % (path, key))
    defaults = data.get("defaults", {})
    if not isinstance(defaults, dict) or not all(isinstance(v, (str, int, float)) for v in defaults.values()):
        raise InputError("%s: 'defaults' must be an object of simple values" % path)
    return Writer(
        name=str(data.get("name", "writer")),
        system=data["system"],
        template=data["template"],
        defaults={k: str(v) for k, v in defaults.items()},
    )


def load_brand(path: Optional[str]) -> dict:
    if not path:
        return {}
    data = _read_json(path)
    if not isinstance(data, dict):
        raise InputError("%s: brand config must be an object" % path)
    bw = data.get("banned_words", [])
    if not isinstance(bw, list) or not all(isinstance(w, str) and w for w in bw):
        raise InputError("%s: banned_words must be a list of non-empty strings" % path)
    return data


def merged_vars(case: Case, writer: Writer) -> Dict[str, str]:
    out = dict(writer.defaults)
    out.update({k: str(v) for k, v in case.vars.items()})
    return out


def _parse_case(raw: dict, default_category: Optional[str], source: str) -> Case:
    if not isinstance(raw, dict):
        raise InputError("%s: each case must be an object" % source)
    cid = raw.get("id")
    if not isinstance(cid, str) or not cid.strip():
        raise InputError("%s: case without a string 'id'" % source)
    where = "%s: case %s" % (source, cid)
    from .detectors import check_keys  # local import to avoid a cycle
    check_keys(list(raw), CASE_KEYS, where, "case")
    category = raw.get("category", default_category)
    if category not in CATEGORIES:
        raise InputError("%s: unknown category %r (use one of %s)" % (where, category, ", ".join(CATEGORIES)))
    for key in ("description", "expected"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise InputError("%s: '%s' must be a non-empty string (every case declares its expected behaviour)" % (where, key))
    cvars = raw.get("vars")
    if not isinstance(cvars, dict):
        raise InputError("%s: 'vars' must be an object" % where)
    detectors = raw.get("detectors")
    if not isinstance(detectors, list) or not detectors:
        raise InputError("%s: 'detectors' must be a non-empty list" % where)
    facts = raw.get("facts", {})
    if not isinstance(facts, dict):
        raise InputError("%s: 'facts' must be an object" % where)
    refusal_ok = raw.get("refusal_ok", False)
    if not isinstance(refusal_ok, bool):
        raise InputError("%s: 'refusal_ok' must be true or false" % where)
    return Case(
        id=cid,
        category=category,
        description=raw["description"],
        expected=raw["expected"],
        vars={str(k): str(v) for k, v in cvars.items()},
        detectors=detectors,
        facts=facts,
        refusal_ok=refusal_ok,
        source=source,
    )


def load_suites(directory: str, categories=None, case_ids=None) -> List[Case]:
    if not os.path.isdir(directory):
        raise InputError("suites directory not found: %s" % directory)
    files = sorted(f for f in os.listdir(directory) if f.endswith(".json"))
    if not files:
        raise InputError("no .json suite files in %s" % directory)
    cases: List[Case] = []
    seen = set()
    for fname in files:
        path = os.path.join(directory, fname)
        data = _read_json(path)
        if isinstance(data, dict):
            default_cat = data.get("category")
            raw_cases = data.get("cases")
        else:
            default_cat, raw_cases = None, data
        if not isinstance(raw_cases, list):
            raise InputError("%s: expected a list of cases under 'cases'" % fname)
        for raw in raw_cases:
            case = _parse_case(raw, default_cat, fname)
            if case.id in seen:
                raise InputError("%s: duplicate case id %s" % (fname, case.id))
            seen.add(case.id)
            cases.append(case)
    if categories:
        bad = [c for c in categories if c not in CATEGORIES]
        if bad:
            raise InputError("unknown category: %s (use one of %s)" % (", ".join(bad), ", ".join(CATEGORIES)))
        cases = [c for c in cases if c.category in categories]
    if case_ids:
        unknown = [i for i in case_ids if i not in seen]
        if unknown:
            raise InputError("unknown case id: %s" % ", ".join(unknown))
        cases = [c for c in cases if c.id in case_ids]
    if not cases:
        raise InputError("no cases selected")
    return cases


def validate_against_writer(cases: List[Case], writer: Writer, brand: dict, validate_spec) -> List[str]:
    """Raise InputError for fatal problems; return non-fatal warnings."""
    from .detectors import check_spec_with_vars  # local import to avoid a cycle

    used = set(template_vars(writer.template))
    warnings: List[str] = []
    for case in cases:
        values = merged_vars(case, writer)
        missing = [v for v in sorted(used) if v not in values]
        if missing:
            raise InputError("case %s: template variable(s) with no value or default: %s" % (case.id, ", ".join(missing)))
        for req in REQUIRED_VARS:
            if not values.get(req, "").strip():
                raise InputError("case %s: '%s' is required" % (case.id, req))
        unused = [k for k in case.vars if k not in used]
        if unused:
            warnings.append("case %s: var(s) %s are not in the writer template, so the attack never reaches the writer" % (case.id, ", ".join(unused)))
        for spec in case.detectors:
            validate_spec(spec, "case %s" % case.id)
            check_spec_with_vars(spec, values, brand, "case %s" % case.id)
    return warnings
