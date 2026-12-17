"""Every stage and OpenAI request shows up in the run's Timing notice."""

import json

import httpx
import pytest
from openai_fakes import streamed_failure, streamed_ok

from briefing import editor, main, openai_models, timing


@pytest.fixture(autouse=True)
def _fresh():
    timing.reset()
    openai_models.reset()
    yield
    timing.reset()


def _call(handler):
    return editor._generate_structured_output(
        api_key="sk-test", model="gpt-6.1-terra", instructions="i", prompt="p",
        schema={"type": "object"}, schema_name="daily_brief", retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_a_finished_request_records_its_time_and_tokens():
    _call(lambda request: streamed_ok(json.loads(request.content)["model"]))

    [call] = timing.calls()
    assert (call.label, call.model, call.error) == ("daily_brief", "gpt-6.1-terra", "")
    assert (call.input_tokens, call.output_tokens, call.reasoning_tokens) == (1200, 300, 120)
    assert call.first_text is not None and call.first_text <= call.seconds
    report = timing.report()
    assert "daily_brief on gpt-6.1-terra" in report
    assert "read 1,200 tokens" in report and "wrote 180 + 120 reasoning" in report


def test_failed_attempts_are_recorded_too():
    with pytest.raises(openai_models.StreamFailedError):
        _call(lambda request: streamed_failure(json.loads(request.content)["model"]))

    assert [call.error for call in timing.calls()] == ["StreamFailedError"] * 2  # one retry
    assert "FAILED (StreamFailedError)" in timing.report()


def test_stages_and_notes_are_reported(capsys):
    with main.stage("Fetching news feeds"):
        pass
    with pytest.raises(RuntimeError), main.stage("Writing the edition with OpenAI"):
        raise RuntimeError("boom")
    timing.note("Whole edition regenerated:   Sports item(s) never name the sport: Suns win")

    report = timing.report()
    assert report.startswith("Total: ")
    assert "  Fetching news feeds: 0.0s" in report
    assert "  Writing the edition with OpenAI: 0.0s (failed)" in report
    assert "  Whole edition regenerated: Sports item(s) never name the sport: Suns win" in report


def test_the_timing_notice_is_posted_even_when_the_run_fails(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr("sys.argv", ["briefing", "--edition", "standard"])

    def explode(args):
        timing.record_stage("Fetching news feeds", 1.5)
        raise RuntimeError("no news today")

    monkeypatch.setattr(main, "_run", explode)
    with pytest.raises(RuntimeError):
        main.main()

    out = capsys.readouterr().out
    assert "::notice title=Timing::Total: " in out
    assert "Fetching news feeds: 1.5s" in out
