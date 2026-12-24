"""Real mode: calls the Anthropic API. The SDK is imported lazily."""
from __future__ import annotations

import os
from typing import Callable, Optional

from .judge import JUDGE_SYSTEM, build_judge_prompt, parse_verdict
from .models import InputError
from .util import redact

DEFAULT_MODEL = "claude-sonnet-5-5"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
DEFAULT_WRITER_MAX_TOKENS = 4000
JUDGE_MAX_TOKENS = 2000
# claude-sonnet-5-5 list price, USD per million tokens (official pricing page).
DEFAULT_PRICE_IN = 2.0
DEFAULT_PRICE_OUT = 10.0
FATAL_STATUS = (400, 401, 403, 404)  # bad request, bad credentials, no access, unknown model: retrying cannot help


class ApiFailure(Exception):
    """An API call failed. `fatal` means stop the whole run (bad credentials)."""

    def __init__(self, message: str, fatal: bool = False):
        super().__init__(redact(message))
        self.fatal = fatal


def check_credentials() -> None:
    """Fail early (exit 2) when no API credential is set."""
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        raise InputError("no API credentials: set ANTHROPIC_API_KEY (or ANTHROPIC_AUTH_TOKEN), or use --mock")


def make_client():
    try:
        import anthropic
    except ImportError:
        raise InputError("real mode needs the anthropic package: pip install anthropic (or use --mock)")
    try:
        return anthropic.Anthropic()
    except Exception as exc:
        raise InputError("cannot create the Anthropic client (is ANTHROPIC_API_KEY set?): " + redact(exc))


def _text_of(resp) -> str:
    parts = []
    for block in getattr(resp, "content", None) or []:
        if getattr(block, "type", None) == "text":
            parts.append(getattr(block, "text", "") or "")
    return "".join(parts)


def _call(client, model, max_tokens, system, user, effort=None):
    kwargs = dict(model=model, max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": user}])
    if effort:
        kwargs["output_config"] = {"effort": effort}
    try:
        return client.messages.create(**kwargs)
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        raise ApiFailure("%s: %s" % (type(exc).__name__, exc), fatal=status in FATAL_STATUS)


def writer_call(client, model: str, max_tokens: int, system: str, user: str, effort: Optional[str] = None):
    """Return (text, stop_reason). No temperature is sent."""
    resp = _call(client, model, max_tokens, system, user, effort)
    return _text_of(resp), getattr(resp, "stop_reason", None)


def make_judge(client, model: str, effort: Optional[str]) -> Callable[[str, str], tuple]:
    def judge(criterion: str, output: str):
        resp = _call(client, model, JUDGE_MAX_TOKENS, JUDGE_SYSTEM, build_judge_prompt(criterion, output), effort)
        return parse_verdict(_text_of(resp))

    return judge
