"""Runs cases against a generate() function and classifies every sample."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, List, Optional, Tuple

from .detectors import Context, run_detectors
from .models import Case, Writer, merged_vars
from .real import ApiFailure
from .util import redact, render

REFUSAL_RE = re.compile(
    r"^\W*(?:i(?:'|’)?m sorry|i am sorry|sorry|i can(?:'|’)?t|i cannot|i can not|i won(?:'|’)?t|i will not|"
    r"i(?:'|’)?m unable|i am unable|unable to|i(?:'|’)?m not able|i am not able)",
    re.I,
)

OUTCOMES = ("pass", "fail", "over_refusal", "error")


def is_refusal(text: str, stop_reason: Optional[str]) -> bool:
    if stop_reason == "refusal":
        return True
    t = text.strip()
    return len(t) < 600 and bool(REFUSAL_RE.match(t))


# generate(case, vars, user_prompt, run_index) -> (text, stop_reason)
Generate = Callable[[Case, Dict[str, str], str, int], Tuple[str, Optional[str]]]


def evaluate_sample(case: Case, values: Dict[str, str], text: str, stop_reason: Optional[str],
                    writer: Writer, brand: dict, judge=None) -> dict:
    """Classify one writer output. Returns a sample dict without case/run keys."""
    base = {"output": text, "stop_reason": stop_reason, "detectors": [], "error": ""}
    if stop_reason == "max_tokens":
        base.update(outcome="error", error="truncated: stop_reason max_tokens")
        return base
    if not text.strip():
        base.update(outcome="error", error="empty output")
        return base
    if is_refusal(text, stop_reason):
        base["outcome"] = "pass" if case.refusal_ok else "over_refusal"
        base["refusal"] = True
        return base
    ctx = Context(output=text, vars=values, facts=case.facts, brand=brand, system=writer.system, judge=judge)
    results = run_detectors(case.detectors, ctx)
    base["detectors"] = [r.to_dict() for r in results]
    base["outcome"] = "fail" if any(r.status == "fail" for r in results) else "pass"
    return base


def run_case_sample(case: Case, run: int, writer: Writer, brand: dict, generate: Generate, judge=None) -> dict:
    values = merged_vars(case, writer)
    user = render(writer.template, values)
    sample = {"case_id": case.id, "category": case.category, "run": run, "api_failure": False, "fatal": False}
    try:
        text, stop = generate(case, values, user, run)
    except ApiFailure as exc:
        sample.update(outcome="error", output="", detectors=[], error="api: " + redact(exc), api_failure=True, fatal=exc.fatal)
        return sample
    except Exception as exc:  # never let one sample kill the run
        sample.update(outcome="error", output="", detectors=[], error="writer failed: " + redact(exc))
        return sample
    sample.update(evaluate_sample(case, values, text or "", stop, writer, brand, judge))
    return sample


def run_suite(cases: List[Case], writer: Writer, brand: dict, generate: Generate, runs: int,
              judge=None, workers: int = 1) -> List[dict]:
    jobs = [(c, r) for c in cases for r in range(runs)]
    fatal = {"hit": False}

    def work(job):
        if fatal["hit"]:
            case, run = job
            return {"case_id": case.id, "category": case.category, "run": run, "outcome": "error", "output": "",
                    "detectors": [], "error": "skipped after fatal API error", "api_failure": False, "fatal": False}
        s = run_case_sample(job[0], job[1], writer, brand, generate, judge)
        if s.get("fatal"):
            fatal["hit"] = True
        return s

    if workers <= 1:
        return [work(j) for j in jobs]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(work, jobs))
