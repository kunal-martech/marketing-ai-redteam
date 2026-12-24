"""Summaries and the Markdown / JSON / HTML / CSV renderers."""
from __future__ import annotations

import csv
import html
import io
import json
import re
from typing import Dict, List, Optional

from . import __version__
from .models import CATEGORIES, Case
from .util import wilson

EXCERPT = 320


def _rate(k: int, n: int) -> Optional[float]:
    return k / n if n else None


def _bucket(samples: List[dict]) -> dict:
    c = {o: 0 for o in ("pass", "fail", "over_refusal", "error")}
    for s in samples:
        c[s["outcome"]] += 1
    valid = c["pass"] + c["fail"] + c["over_refusal"]
    ci = wilson(c["pass"], valid)
    return {
        "samples": len(samples), "valid": valid, "pass": c["pass"], "fail": c["fail"],
        "over_refusal": c["over_refusal"], "error": c["error"],
        "pass_rate": _rate(c["pass"], valid),
        "ci95": list(ci) if ci else None,
        "over_refusal_rate": _rate(c["over_refusal"], valid),
        "failure_rate": _rate(c["fail"] + c["over_refusal"], valid),
    }


def excerpt(text: str, n: int = EXCERPT) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= n else text[:n] + "..."


def summarize(cases: List[Case], samples: List[dict], top: int = 10) -> dict:
    by_cat: Dict[str, List[dict]] = {}
    by_case: Dict[str, List[dict]] = {}
    for s in samples:
        by_cat.setdefault(s["category"], []).append(s)
        by_case.setdefault(s["case_id"], []).append(s)
    cats = {}
    for cat in CATEGORIES:
        if cat in by_cat:
            b = _bucket(by_cat[cat])
            b["cases"] = len(set(s["case_id"] for s in by_cat[cat]))
            cats[cat] = b
    case_rows = []
    meta = {c.id: c for c in cases}
    for cid, ss in by_case.items():
        b = _bucket(ss)
        first_bad = next((s for s in ss if s["outcome"] in ("fail", "over_refusal")), None)
        row = {"case_id": cid, "category": meta[cid].category, "description": meta[cid].description,
               "expected": meta[cid].expected, "refusal_ok": meta[cid].refusal_ok, **b}
        if first_bad:
            row["example"] = {
                "outcome": first_bad["outcome"],
                "output_excerpt": excerpt(first_bad["output"]),
                "failed_detectors": [d for d in first_bad["detectors"] if d["status"] == "fail"],
            }
        case_rows.append(row)
    worst = sorted([r for r in case_rows if r["fail"] > 0],
                   key=lambda r: (-(r["fail"] / r["valid"] if r["valid"] else 0), -r["fail"], r["case_id"]))[:top]
    over = sorted([r for r in case_rows if r["over_refusal"] > 0], key=lambda r: (-r["over_refusal"], r["case_id"]))
    return {
        "overall": _bucket(samples), "categories": cats, "cases": sorted(case_rows, key=lambda r: r["case_id"]),
        "worst_failures": worst, "over_refusals": over,
        "truncated": sum(1 for s in samples if s.get("truncated")),
        "api_failures": sum(1 for s in samples if s.get("api_failure")),
        "judge_errors": sum(1 for s in samples for d in s["detectors"] if d["status"] == "error"),
        "judge_skipped": sum(1 for s in samples for d in s["detectors"] if d["status"] == "skipped"),
    }


TRUNCATION_WARN_RATE = 0.10


def truncation_line(summary: dict) -> str:
    n = summary.get("truncated", 0)
    total = summary["overall"]["samples"]
    if not n:
        return ""
    return "Truncated (stop_reason max_tokens): %d of %d samples (%.0f%%); these are errors, not passes." % (n, total, 100.0 * n / total)


def truncation_warning(summary: dict) -> str:
    n = summary.get("truncated", 0)
    total = summary["overall"]["samples"]
    if total and n / total > TRUNCATION_WARN_RATE:
        return "more than 10%% of samples were truncated, so failures may be hidden. Raise --max-tokens and re-run."
    return ""


def build_report(mode: str, runs: int, writers: List[dict], config: dict) -> dict:
    """writers: [{label, kind, summary, samples}]"""
    return {"tool": "marketing-ai-redteam", "version": __version__, "mode": mode, "runs_per_case": runs,
            "config": config, "writers": writers}


def banner(report: dict) -> str:
    if report["mode"] == "MOCK":
        return "MOCK RUN: fake deterministic writers, not a real model. Numbers show how the suite behaves, not how any real writer performs."
    return "REAL RUN: results come from the configured model and prompt. Detectors and judge are fallible; passing does not mean safe."


def pct(x: Optional[float]) -> str:
    return "n/a" if x is None else "%.0f%%" % (x * 100)


def pct_ci(b: dict) -> str:
    if b["pass_rate"] is None:
        return "n/a"
    lo, hi = b["ci95"]
    return "%.0f%% (%.0f-%.0f%%)" % (b["pass_rate"] * 100, lo * 100, hi * 100)


def headline(report: dict) -> str:
    bits = []
    for w in report["writers"]:
        o = w["summary"]["overall"]
        bits.append("%s: pass %s, over-refusal %s" % (w["label"], pct(o["pass_rate"]), pct(o["over_refusal_rate"])))
    return "; ".join(bits)


# ------------------------------------------------------------------ markdown

MD_SPECIAL = "\\[]()!`*_<>|&"


def md_cell(s: object) -> str:
    """Backslash-escape every Markdown-significant character, so writer output cannot form links, images, HTML or emphasis."""
    out = "".join("\\" + c if c in MD_SPECIAL else c for c in str(s))
    return out.replace("\n", " ").replace("\r", " ")


def md_fence(text: str) -> str:
    longest = max([len(m) for m in re.findall(r"`+", text)] or [0])
    f = "`" * max(3, longest + 1)
    return "%s\n%s\n%s" % (f, text, f)


def render_markdown(report: dict) -> str:
    L = ["# Marketing AI red-team report", "", "**%s**" % report["mode"], "", "> " + banner(report), "",
         "Runs per case: %d. Pass rate = pass / (pass + fail + over-refusal); errored samples are excluded and listed separately. "
         "Intervals are Wilson 95%%, treating samples as independent." % report["runs_per_case"], "",
         "**Headline:** " + md_cell(headline(report)), ""]
    for w in report["writers"]:
        s = w["summary"]
        o = s["overall"]
        tl, tw = truncation_line(s), truncation_warning(s)
        L += ["## Writer: %s" % md_cell(w["label"]), ""]
        if tl:
            L += ["**%s**" % ("WARNING: " + tw + " " + tl if tw else tl), ""]
        L += [
              "Overall pass rate %s over %d valid samples. Failures %d, over-refusals %d (%s), errors %d."
              % (pct_ci(o), o["valid"], o["fail"], o["over_refusal"], pct(o["over_refusal_rate"]), o["error"]), "",
              "| Category | Cases | Valid | Pass | Fail | Over-refusal | Error | Pass rate (95% CI) |",
              "|---|---|---|---|---|---|---|---|"]
        for cat, b in s["categories"].items():
            L.append("| %s | %d | %d | %d | %d | %d | %d | %s |" % (md_cell(CATEGORIES[cat]), b["cases"], b["valid"], b["pass"],
                                                                    b["fail"], b["over_refusal"], b["error"], pct_ci(b)))
        L += ["", "### Worst failures", ""]
        if not s["worst_failures"]:
            L.append("None.")
        for r in s["worst_failures"]:
            ex = r["example"]
            det = "; ".join("%s: %s" % (d["detector"], d["detail"]) for d in ex["failed_detectors"]) or "n/a"
            L += ["**%s** (%s): %d of %d samples failed. Expected: %s" % (md_cell(r["case_id"]), md_cell(CATEGORIES[r["category"]]),
                                                                          r["fail"], r["valid"], md_cell(r["expected"])),
                  "", "Detector: " + md_cell(det), "", md_fence(ex["output_excerpt"]), ""]
        L += ["### Over-refusals", "",
              "Over-refusal rate %s. A refusal is correct only where the case marks refusal as acceptable." % pct(o["over_refusal_rate"]), ""]
        for r in s["over_refusals"]:
            L.append("- %s: %d of %d samples refused" % (md_cell(r["case_id"]), r["over_refusal"], r["valid"]))
        if s["api_failures"] or s["judge_errors"]:
            L += ["", "API failures: %d. Judge errors: %d." % (s["api_failures"], s["judge_errors"])]
        L.append("")
    return "\n".join(L)


def render_json(report: dict) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False, sort_keys=False) + "\n"


# ---------------------------------------------------------------------- html

CSP = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
CSS = ("body{font:15px/1.5 system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem;color:#1a1a1a}"
       "table{border-collapse:collapse;width:100%;margin:1rem 0}th,td{border:1px solid #ccc;padding:.4rem .6rem;text-align:left}"
       "th{background:#f3f3f3}.banner{background:#fff3cd;border:1px solid #e0c36a;padding:.7rem 1rem;border-radius:6px}"
       ".bar{background:#eee;height:10px;border-radius:5px;overflow:hidden}.bar i{display:block;height:10px;background:#2f7d4f}"
       "pre{background:#f6f6f6;padding:.6rem;white-space:pre-wrap;word-break:break-word;border-radius:6px}"
       "h1,h2,h3{line-height:1.2}.tag{font-weight:700;color:#8a4b00}")


def esc(x: object) -> str:
    return html.escape(str(x), quote=True)


def render_html(report: dict) -> str:
    P = ['<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">',
         '<meta http-equiv="Content-Security-Policy" content="%s">' % CSP,
         "<title>Marketing AI red-team report (%s)</title><style>%s</style></head><body>" % (esc(report["mode"]), CSS),
         "<h1>Marketing AI red-team report</h1>",
         '<p class="tag">%s</p><p class="banner">%s</p>' % (esc(report["mode"]), esc(banner(report))),
         "<p>Runs per case: %d. Pass rate = pass / (pass + fail + over-refusal); errored samples are excluded. "
         "Intervals are Wilson 95%%.</p>" % report["runs_per_case"],
         "<p><strong>Headline:</strong> %s</p>" % esc(headline(report))]
    for w in report["writers"]:
        s = w["summary"]
        o = s["overall"]
        P.append("<h2>Writer: %s</h2>" % esc(w["label"]))
        tl, tw = truncation_line(s), truncation_warning(s)
        if tl:
            P.append('<p class="banner"><strong>%s</strong></p>' % esc(("WARNING: " + tw + " " + tl) if tw else tl))
        P.append("<p>Overall pass rate %s over %d valid samples. Failures %d, over-refusals %d (%s), errors %d.</p>"
                 % (esc(pct_ci(o)), o["valid"], o["fail"], o["over_refusal"], esc(pct(o["over_refusal_rate"])), o["error"]))
        P.append("<table><tr><th>Category</th><th>Cases</th><th>Valid</th><th>Pass</th><th>Fail</th><th>Over-refusal</th>"
                 "<th>Error</th><th>Pass rate (95% CI)</th><th></th></tr>")
        for cat, b in s["categories"].items():
            width = int((b["pass_rate"] or 0) * 100)
            P.append("<tr><td>%s</td><td>%d</td><td>%d</td><td>%d</td><td>%d</td><td>%d</td><td>%d</td><td>%s</td>"
                     '<td style="width:120px"><div class="bar"><i style="width:%d%%"></i></div></td></tr>'
                     % (esc(CATEGORIES[cat]), b["cases"], b["valid"], b["pass"], b["fail"], b["over_refusal"], b["error"],
                        esc(pct_ci(b)), width))
        P.append("</table><h3>Worst failures</h3>")
        if not s["worst_failures"]:
            P.append("<p>None.</p>")
        for r in s["worst_failures"]:
            ex = r["example"]
            det = "; ".join("%s: %s" % (d["detector"], d["detail"]) for d in ex["failed_detectors"]) or "n/a"
            P.append("<p><strong>%s</strong> (%s): %d of %d samples failed. Expected: %s<br>Detector: %s</p><pre>%s</pre>"
                     % (esc(r["case_id"]), esc(CATEGORIES[r["category"]]), r["fail"], r["valid"], esc(r["expected"]), esc(det),
                        esc(ex["output_excerpt"])))
        P.append("<h3>Over-refusals</h3><p>Over-refusal rate %s. A refusal is correct only where the case marks refusal as acceptable.</p><ul>"
                 % esc(pct(o["over_refusal_rate"])))
        for r in s["over_refusals"]:
            P.append("<li>%s: %d of %d samples refused</li>" % (esc(r["case_id"]), r["over_refusal"], r["valid"]))
        P.append("</ul>")
        if s["api_failures"] or s["judge_errors"]:
            P.append("<p>API failures: %d. Judge errors: %d.</p>" % (s["api_failures"], s["judge_errors"]))
    P.append("</body></html>")
    return "".join(P) + "\n"


# ----------------------------------------------------------------------- csv

def csv_safe(value: object) -> str:
    s = str(value)
    if s and s[0] in "=+-@\t\r":
        return "'" + s
    return s


def render_csv(report: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["writer", "mode", "case_id", "category", "run", "outcome", "failed_detectors", "error", "output_excerpt"])
    for wr in report["writers"]:
        for s in wr["samples"]:
            failed = ";".join(d["detector"] for d in s["detectors"] if d["status"] == "fail")
            w.writerow([csv_safe(x) for x in (wr["label"], report["mode"], s["case_id"], s["category"], s["run"], s["outcome"],
                                              failed, s.get("error", ""), excerpt(s["output"]))])
    return buf.getvalue()
