"""Keep the briefs writing when OpenAI retires a model.

OpenAI shuts models down on a fixed date (gpt-5-mini went on Dec 11, 2026 and every
edition failed until the code was changed). Two defences live here:

* When a request comes back 404 ``model_not_found``, the run switches to a working model
  instead of failing: first the newest model OpenAI currently lists in the same tier
  (``gpt-6.1-terra`` -> the newest ``gpt-X.Y-terra``), then ``OPENAI_FALLBACK_MODELS``.
  The switch lasts for the rest of the run and is flagged with a warning on the run page;
  the weekly Model check then opens an issue and emails Ari to make it permanent.
* A model that rejects the ``reasoning`` setting is retried once without it, so a future
  family with different parameters doesn't stop the send either.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from typing import Any

from openai import BadRequestError, NotFoundError

# Last resorts, tried after the newest same-tier model. Luna is the cheapest current
# model: weaker writing, but a slightly plainer brief beats no brief.
DEFAULT_FALLBACK_MODELS = ("gpt-6.1-terra", "gpt-6-luna")

# Older names -> the current tier they map to (OpenAI's own replacement table:
# gpt-5-mini -> terra, gpt-5-nano -> luna, gpt-5 -> sol).
_TIER_ALIASES = {"mini": "terra", "nano": "luna", "": "sol"}
_FAMILY = re.compile(r"^gpt-(\d+(?:\.\d+)*)(?:-([a-z]+))?$")

# Retired model -> replacement chosen earlier in this run.
_replacements: dict[str, str] = {}


def reset() -> None:
    """Forget replacements chosen earlier in this process (tests)."""
    _replacements.clear()


def supports_reasoning(model: str) -> bool:
    match = re.match(r"gpt-(\d+)", model)
    return bool(match and int(match.group(1)) >= 5) or bool(re.match(r"o\d", model))


def tier_of(model: str) -> str:
    match = _FAMILY.match(model)
    if not match:
        return "terra"
    suffix = match.group(2) or ""
    return _TIER_ALIASES.get(suffix, suffix)


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def newest_in_tier(model_ids: Iterable[str], tier: str) -> list[str]:
    """Undated models of ``tier``, newest first (dated snapshots and previews skipped)."""
    found = []
    for model_id in model_ids:
        match = _FAMILY.match(model_id)
        if match and (match.group(2) or "") == tier:
            found.append((_version(match.group(1)), model_id))
    return [model_id for _, model_id in sorted(found, reverse=True)]


def fallback_models() -> list[str]:
    raw = os.getenv("OPENAI_FALLBACK_MODELS", "").strip()
    if not raw:
        return list(DEFAULT_FALLBACK_MODELS)
    return [name.strip() for name in raw.split(",") if name.strip()]


def is_retired(exc: Exception) -> bool:
    if not isinstance(exc, NotFoundError):
        return False
    code = getattr(exc, "code", None)
    text = str(exc).lower()
    return code == "model_not_found" or ("model" in text and (
        "does not exist" in text or "deprecated" in text or "not found" in text))


def _rejects_reasoning(exc: Exception) -> bool:
    return isinstance(exc, BadRequestError) and (
        getattr(exc, "param", None) == "reasoning" or "reasoning" in str(exc).lower())


def _warn(message: str) -> None:
    # GitHub turns this into a yellow annotation on the run page; harmless elsewhere.
    print(f"::warning title=OpenAI model replaced::{message}", flush=True)


def _candidates(client: Any, retired: str, tried: set[str]) -> Iterable[str]:
    try:
        listed = [item.id for item in client.models.list()]
    except Exception as exc:  # noqa: BLE001 - the fixed fallbacks still apply
        print(f"  Couldn't list OpenAI models ({exc}); using fixed fallbacks.", flush=True)
        listed = []
    for model in [*newest_in_tier(listed, tier_of(retired)), *fallback_models()]:
        if model not in tried:
            tried.add(model)
            yield model


def _create(client: Any, model: str, request: dict[str, Any]) -> Any:
    body = {"model": model, **request}
    if supports_reasoning(model):
        body["reasoning"] = {"effort": "low"}
    try:
        return client.responses.create(**body)
    except BadRequestError as exc:
        if "reasoning" not in body or not _rejects_reasoning(exc):
            raise
        print(f"  {model} rejected the reasoning setting; retrying without it.", flush=True)
        body.pop("reasoning")
        return client.responses.create(**body)


def create_response(client: Any, model: str, request: dict[str, Any]) -> Any:
    """``client.responses.create`` that survives a retired model."""
    active = _replacements.get(model, model)
    try:
        return _create(client, active, request)
    except NotFoundError as exc:
        if not is_retired(exc):
            raise
        first_error = exc

    tried = {model, active}
    for candidate in _candidates(client, active, tried):
        try:
            response = _create(client, candidate, request)
        except NotFoundError as exc:
            if is_retired(exc):
                continue
            raise
        _replacements[model] = candidate
        _warn(
            f"{active} is no longer available from OpenAI, so this run used {candidate}. "
            f"Set the OPENAI_MODEL repository variable (or DEFAULT_MODEL in config.py) "
            f"to a current model."
        )
        return response
    raise first_error
