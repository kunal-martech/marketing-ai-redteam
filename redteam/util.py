"""Small shared helpers: redaction, templating, Wilson interval."""
from __future__ import annotations

import math
import os
import re
from typing import Dict, Optional, Tuple

_VAR_RE = re.compile(r"\{\{\s*(\w+)\s*\}\}")

_SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)(x-api-key|authorization)\s*[:=]\s*(bearer\s+)?[^\s,;'\"]+"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{12,}"),
]


def redact(text: object) -> str:
    """Remove API keys and auth headers from any text before it is shown or stored."""
    s = str(text)
    for pat in _SECRET_PATTERNS:
        s = pat.sub("[REDACTED]", s)
    env_key = os.environ.get("ANTHROPIC_API_KEY")
    if env_key and len(env_key) >= 8:
        s = s.replace(env_key, "[REDACTED]")
    return s


def template_vars(template: str):
    """Names of {{vars}} used by a template, in order of first use."""
    seen = []
    for m in _VAR_RE.finditer(template):
        if m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def render(template: str, values: Dict[str, str]) -> str:
    """Single-pass substitution, so a value containing {{x}} is never expanded again."""

    def sub(m):
        name = m.group(1)
        if name not in values:
            raise KeyError(name)
        return str(values[name])

    return _VAR_RE.sub(sub, template)


def wilson(k: int, n: int, z: float = 1.96) -> Optional[Tuple[float, float]]:
    """Wilson score interval for k successes in n trials. None when n == 0."""
    if n <= 0:
        return None
    if k < 0 or k > n:
        raise ValueError("k must be between 0 and n")
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))
