"""Retired OpenAI models are replaced mid-run instead of failing the send."""

import json

import httpx
import pytest
from openai_fakes import streamed_failure, streamed_ok

from briefing import editor, modelcheck, openai_models


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    openai_models.reset()
    monkeypatch.delenv("OPENAI_FALLBACK_MODELS", raising=False)
    yield
    openai_models.reset()


def _ok(model: str) -> httpx.Response:
    return streamed_ok(model)


def _retired(model: str) -> httpx.Response:
    return httpx.Response(404, json={"error": {
        "code": "model_not_found", "param": None, "type": "invalid_request_error",
        "message": f"The model `{model}` has been deprecated",
    }})


def _call(handler, model="gpt-5-mini"):
    return editor._generate_structured_output(
        api_key="sk-test", model=model, instructions="i", prompt="p",
        schema={"type": "object", "properties": {"ok": {"type": "boolean"}},
                "required": ["ok"], "additionalProperties": False},
        schema_name="probe", retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


LISTED = ["gpt-6.1-terra", "gpt-6.2-terra", "gpt-6.2-terra-2026-11-20", "gpt-6-luna",
          "gpt-6.2-sol", "gpt-5.6-terra"]


def test_retired_model_switches_to_newest_same_tier_and_sticks(capsys):
    calls = []

    def handler(request):
        if request.url.path.endswith("/models"):
            calls.append("list")
            return httpx.Response(200, json={"object": "list", "data": [
                {"id": m, "object": "model", "created": 1, "owned_by": "openai"}
                for m in LISTED]})
        model = json.loads(request.content)["model"]
        calls.append(model)
        return _retired(model) if model == "gpt-5-mini" else _ok(model)

    assert _call(handler) == {"ok": True}
    assert calls == ["gpt-5-mini", "list", "gpt-6.2-terra"]
    assert "::warning title=OpenAI model replaced::gpt-5-mini" in capsys.readouterr().out

    calls.clear()
    assert _call(handler) == {"ok": True}
    assert calls == ["gpt-6.2-terra"]  # remembered for the rest of the run


def test_fixed_fallbacks_when_models_list_fails(monkeypatch):
    monkeypatch.setenv("OPENAI_FALLBACK_MODELS", "gpt-gone, gpt-6-luna")
    calls = []

    def handler(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(500, json={"error": {"message": "boom"}})
        model = json.loads(request.content)["model"]
        calls.append(model)
        return _ok(model) if model == "gpt-6-luna" else _retired(model)

    assert _call(handler, model="gpt-6.1-terra") == {"ok": True}
    assert calls == ["gpt-6.1-terra", "gpt-gone", "gpt-6-luna"]


def test_everything_retired_raises_the_original_error():
    def handler(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"object": "list", "data": []})
        return _retired(json.loads(request.content)["model"])

    with pytest.raises(Exception, match="gpt-5-mini"):
        _call(handler)


def test_other_404s_are_not_treated_as_retirement():
    def handler(request):
        return httpx.Response(404, json={"error": {"message": "Not here", "code": None}})

    with pytest.raises(Exception, match="Not here"):
        _call(handler)


def test_reasoning_rejected_is_retried_without_it():
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if "reasoning" in body:
            return httpx.Response(400, json={"error": {
                "message": "Unsupported parameter: 'reasoning'", "param": "reasoning",
                "code": "unsupported_parameter", "type": "invalid_request_error"}})
        return _ok(body["model"])

    assert _call(handler, model="gpt-7-terra") == {"ok": True}
    assert [("reasoning" in b) for b in bodies] == [True, False]


def test_requests_are_streamed():
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        return _ok(body["model"])

    assert _call(handler, model="gpt-6.1-terra") == {"ok": True}
    # Dec 17, 2026: the standard edition took >5 min on gpt-6.1-terra; unstreamed, OpenAI
    # sent nothing until it finished, so the read timeout fired twice and the send failed.
    assert bodies[0]["stream"] is True


def test_failed_stream_is_retried_once(capsys):
    calls = []

    def handler(request):
        calls.append(1)
        model = json.loads(request.content)["model"]
        return streamed_failure(model) if len(calls) == 1 else _ok(model)

    assert _call(handler, model="gpt-6.1-terra") == {"ok": True}
    assert len(calls) == 2
    assert "retrying once" in capsys.readouterr().out


def test_stream_failing_twice_raises():
    def handler(request):
        return streamed_failure(json.loads(request.content)["model"])

    with pytest.raises(openai_models.StreamFailedError, match="server_error|server had"):
        _call(handler, model="gpt-6.1-terra")


def test_tiers_and_reasoning_support():
    assert openai_models.tier_of("gpt-5-mini") == "terra"
    assert openai_models.tier_of("gpt-5-nano") == "luna"
    assert openai_models.tier_of("gpt-6.1-terra") == "terra"
    assert openai_models.newest_in_tier(LISTED, "terra")[:2] == ["gpt-6.2-terra", "gpt-6.1-terra"]
    assert openai_models.supports_reasoning("gpt-6.1-terra")
    assert openai_models.supports_reasoning("o3")
    assert not openai_models.supports_reasoning("gpt-4o")


PAGE = """# Deprecations

## Upcoming deprecations

| Shutdown date    | Affected model | Status | Recommended replacement | Notice date |
| ---------------- | -------------- | ------ | ----------------------- | ----------- |
| **Dec 11, 2026** | <a id="gpt-5"></a>`gpt-5`, `gpt-5-2025-08-07` | Deprecated | `gpt-6.2-sol` | Jun 11, 2026 |
| **Dec 11, 2026** | `gpt-5-mini`, `gpt-5-mini-2025-08-07` | Deprecated | `gpt-6.1-terra` | Jun 11, 2026 |
| **Jun 3, 2027** | `gpt-6.1-terra` | Deprecated | `gpt-7-terra` | Dec 3, 2026 |

Some prose.

| Shutdown date | Model / system | Recommended replacement |
|---|---|---|
| 2026-09-28 | gpt-3.5-turbo-instruct | gpt-5.6-terra |
"""


def test_parse_deprecations_page():
    rows = modelcheck.parse_deprecations(PAGE)
    by_model = {r.model: r for r in rows}
    assert by_model["gpt-5-mini"].shutdown == "Dec 11, 2026"
    assert by_model["gpt-5-mini"].replacement == "gpt-6.1-terra"
    assert by_model["gpt-5"].replacement == "gpt-6.2-sol"
    assert by_model["gpt-3.5-turbo-instruct"].replacement == "gpt-5.6-terra"
    assert "Shutdown date" not in by_model


def test_report_for_scheduled_and_missing_models():
    rows = modelcheck.parse_deprecations(PAGE)
    title, body = modelcheck.build_report("gpt-6.1-terra", rows, LISTED)
    assert title == "OpenAI model gpt-6.1-terra needs replacing"
    assert "Jun 3, 2027" in body and "gpt-7-terra" in body

    title, body = modelcheck.build_report("gpt-5-mini", rows, LISTED)
    assert "no longer available" in body and "gpt-6.2-terra" in body

    assert modelcheck.build_report("gpt-6.2-terra", rows, LISTED) is None
