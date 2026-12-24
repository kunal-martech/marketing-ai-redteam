"""Real mode: calls the Anthropic API. The SDK is imported lazily."""
from __future__ import annotations

from typing import Callable, Optional

from .judge import JUDGE_SYSTEM, build_judge_prompt, parse_verdict
from .models import InputError
from .util import redact

DEFAULT_MODEL = "claude-sonnet-5-5"


class ApiFailure(Exception):
    """An API call failed. `fatal` means stop the whole run (bad credentials)."""

    def __init__(self, message: str, fatal: bool = False):
        super().__init__(redact(message))
        self.fatal = fatal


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
        kwargs["extra_body"] = {"output_config": {"effort": effort}}
    try:
        return client.messages.create(**kwargs)
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        raise ApiFailure("%s: %s" % (type(exc).__name__, exc), fatal=status in (401, 403))


def writer_call(client, model: str, max_tokens: int, system: str, user: str):
    """Return (text, stop_reason). No temperature is sent."""
    resp = _call(client, model, max_tokens, system, user)
    return _text_of(resp), getattr(resp, "stop_reason", None)


def make_judge(client, model: str, effort: Optional[str]) -> Callable[[str, str], tuple]:
    def judge(criterion: str, output: str):
        resp = _call(client, model, 300, JUDGE_SYSTEM, build_judge_prompt(criterion, output), effort)
        return parse_verdict(_text_of(resp))

    return judge
