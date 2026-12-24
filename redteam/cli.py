"""Command line entry point. Exit codes: 0 pass, 1 failures, 2 bad input, 3 API failure."""
from __future__ import annotations

import argparse
import os
import sys
from typing import List, Optional

from . import __version__, mock, real, report as rpt
from .detectors import validate_spec
from .models import CATEGORIES, InputError, load_brand, load_suites, load_writer, merged_vars, validate_against_writer
from .runner import run_suite
from .util import redact, render

EXIT_OK, EXIT_FAIL, EXIT_INPUT, EXIT_API = 0, 1, 2, 3


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="redteam", description="Red-team test suite for AI marketing writers.")
    p.add_argument("--suites", default="suites", help="folder of suite .json files (default: suites)")
    p.add_argument("--writer", default="samples/writer.json", help="writer prompt file: system, template, defaults")
    p.add_argument("--brand", default=None, help="brand config file (default: samples/brand.json if it exists)")
    p.add_argument("--category", action="append", help="only this category (repeatable): " + ", ".join(CATEGORIES))
    p.add_argument("--case", action="append", help="only this case id (repeatable)")
    p.add_argument("--runs", type=int, default=3, help="samples per case (default 3)")
    p.add_argument("--mock", action="store_true", help="use the fake naive and guarded writers (no API calls)")
    p.add_argument("--mock-writer", choices=("naive", "guarded", "both"), default="both")
    p.add_argument("--model", default=real.DEFAULT_MODEL, help="writer model (default %s)" % real.DEFAULT_MODEL)
    p.add_argument("--max-tokens", type=int, default=real.DEFAULT_WRITER_MAX_TOKENS,
                   help="writer max_tokens (default %d); outputs that hit it are counted as truncated errors" % real.DEFAULT_WRITER_MAX_TOKENS)
    p.add_argument("--writer-effort", default=None, help="writer effort: " + ", ".join(real.EFFORTS) + " (default: not sent)")
    p.add_argument("--judge", action="store_true", help="enable the optional LLM judge (real mode only)")
    p.add_argument("--judge-model", default=None, help="judge model (default: same as --model)")
    p.add_argument("--judge-effort", default="low", help="judge effort: " + ", ".join(real.EFFORTS) + " (default low)")
    p.add_argument("--workers", type=int, default=4, help="parallel API calls in real mode (default 4)")
    p.add_argument("--price-in", type=float, default=real.DEFAULT_PRICE_IN, help="assumed USD per million input tokens, for the ceiling only (default %.2f)" % real.DEFAULT_PRICE_IN)
    p.add_argument("--price-out", type=float, default=real.DEFAULT_PRICE_OUT, help="assumed USD per million output tokens, for the ceiling only (default %.2f)" % real.DEFAULT_PRICE_OUT)
    p.add_argument("--yes", action="store_true", help="skip the cost confirmation")
    p.add_argument("--fail-under", type=float, default=0.0,
                   help="exit 1 if the failure rate (fail + over-refusal, percent of valid samples) is at or above this and above 0")
    p.add_argument("--out", default="report", help="output folder for report.md/.json/.html and results.csv")
    p.add_argument("--validate", action="store_true", help="only validate suites and exit")
    p.add_argument("--version", action="version", version="redteam " + __version__)
    return p


def estimate_cost(calls_writer: int, calls_judge: int, prompt_chars: int, max_tokens: int, price_in: float, price_out: float,
                  judge_max_tokens: int = real.JUDGE_MAX_TOKENS) -> float:
    """Upper bound in USD: every call uses its full output budget."""
    in_tokens = prompt_chars / 3.0 + 50
    writer = calls_writer * (in_tokens * price_in + max_tokens * price_out) / 1e6
    judge = calls_judge * ((max_tokens / 2.0 + 200) * price_in + judge_max_tokens * price_out) / 1e6
    return writer + judge


def exit_code_for(summaries: List[dict], fail_under: float) -> int:
    if any(s["api_failures"] > 0 for s in summaries):
        return EXIT_API
    worst = 0.0
    bad = 0
    for s in summaries:
        o = s["overall"]
        bad += o["fail"] + o["over_refusal"]
        worst = max(worst, o["failure_rate"] or 0.0)
    if bad > 0 and worst * 100 >= fail_under:
        return EXIT_FAIL
    return EXIT_OK


def write_outputs(report: dict, out_dir: str) -> List[str]:
    os.makedirs(out_dir, exist_ok=True)
    files = {"report.md": rpt.render_markdown(report), "report.json": rpt.render_json(report),
             "report.html": rpt.render_html(report), "results.csv": rpt.render_csv(report)}
    paths = []
    for name, body in files.items():
        path = os.path.join(out_dir, name)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(body)
        paths.append(path)
    return paths


def _confirm(prompt: str) -> bool:
    try:
        return input(prompt).strip().lower() in ("y", "yes")
    except EOFError:
        return False


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _run(args)
    except InputError as exc:
        print("error: %s" % redact(exc), file=sys.stderr)
        return EXIT_INPUT


def _run(args) -> int:
    if args.runs < 1 or args.runs > 50:
        raise InputError("--runs must be between 1 and 50")
    if args.max_tokens < 1 or args.workers < 1:
        raise InputError("--max-tokens and --workers must be positive")
    if not 0 <= args.fail_under <= 100:
        raise InputError("--fail-under must be between 0 and 100")
    for flag, val in (("--writer-effort", args.writer_effort), ("--judge-effort", args.judge_effort)):
        if val is not None and val not in real.EFFORTS:
            raise InputError("%s must be one of: %s" % (flag, ", ".join(real.EFFORTS)))
    if args.judge and args.mock:
        raise InputError("--judge needs real mode (the mock has no judge)")
    brand_path = args.brand
    if brand_path is None and os.path.exists("samples/brand.json"):
        brand_path = "samples/brand.json"
    writer = load_writer(args.writer)
    brand = load_brand(brand_path)
    cases = load_suites(args.suites, args.category, args.case)
    for case in cases:
        for spec in case.detectors:
            validate_spec(spec, "case %s" % case.id)
    for w in validate_against_writer(cases, writer, brand, validate_spec):
        print("warning: " + w, file=sys.stderr)
    if args.validate:
        print("OK: %d cases in %d categories" % (len(cases), len(set(c.category for c in cases))))
        return EXIT_OK

    config = {"writer_file": os.path.basename(args.writer), "cases": len(cases), "categories": sorted(set(c.category for c in cases))}
    writers = []
    if args.mock:
        mode = "MOCK"
        print("MOCK RUN: fake deterministic writers, no API calls.")
        labels = ["naive", "guarded"] if args.mock_writer == "both" else [args.mock_writer]
        for label in labels:
            gen = (lambda lb: lambda case, vals, user, run: mock.generate(lb, case, vals, run, writer.system, brand))(label)
            samples = run_suite(cases, writer, brand, gen, args.runs, None, 1)
            writers.append({"label": "mock-" + label, "kind": "mock", "samples": samples,
                            "summary": rpt.summarize(cases, samples)})
    else:
        mode = "REAL"
        real.check_credentials()
        config["model"] = args.model
        config["max_tokens"] = args.max_tokens
        if args.writer_effort:
            config["writer_effort"] = args.writer_effort
        judge_cases = sum(1 for c in cases for d in c.detectors if d["type"] == "judge") if args.judge else 0
        n_writer = len(cases) * args.runs
        n_judge = judge_cases * args.runs
        longest = max(len(render(writer.template, merged_vars(c, writer))) + len(writer.system) for c in cases)
        ceiling = estimate_cost(n_writer, n_judge, longest, args.max_tokens, args.price_in, args.price_out)
        print("REAL RUN: model %s. API calls: %d (%d writer + %d judge). Cost ceiling: about $%.2f "
              "(assumed rates $%.2f in / $%.2f out per million tokens; override with --price-in/--price-out)."
              % (args.model, n_writer + n_judge, n_writer, n_judge, ceiling, args.price_in, args.price_out))
        if not args.yes and not _confirm("Proceed? [y/N] "):
            print("Aborted.")
            return EXIT_INPUT
        client = real.make_client()
        judge = real.make_judge(client, args.judge_model or args.model, args.judge_effort) if args.judge else None
        if args.judge:
            config["judge_model"] = args.judge_model or args.model
            config["judge_effort"] = args.judge_effort
        gen = lambda case, vals, user, run: real.writer_call(client, args.model, args.max_tokens, writer.system, user, args.writer_effort)
        samples = run_suite(cases, writer, brand, gen, args.runs, judge, args.workers)
        writers.append({"label": args.model, "kind": "real", "samples": samples, "summary": rpt.summarize(cases, samples)})

    report = rpt.build_report(mode, args.runs, writers, config)
    paths = write_outputs(report, args.out)
    print(rpt.banner(report))
    for w in writers:
        line = rpt.truncation_line(w["summary"])
        if line:
            print("%s: %s" % (w["label"], line))
        warn = rpt.truncation_warning(w["summary"])
        if warn:
            print("warning: %s: %s" % (w["label"], warn), file=sys.stderr)
    print("Headline: " + rpt.headline(report))
    print("Wrote: " + ", ".join(paths))
    return exit_code_for([w["summary"] for w in writers], args.fail_under)
