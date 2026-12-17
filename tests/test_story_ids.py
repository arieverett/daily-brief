"""The editor names stories by id; the real source and link come from the candidate."""

import json
from datetime import UTC, date, datetime

from briefing import editor, sports, story_ids
from briefing.alignment import Pick, Picks, alignment_prompt
from briefing.editorial import validate_edition
from briefing.models import Candidate, edition_from_dict

LONG = "https://news.google.com/rss/articles/CBMi" + "x" * 400 + "?oc=5"


def _candidates():
    return [
        Candidate(country="Sweden", title="Riksbank holds at 2%", url=LONG + "a",
                  source="Reuters", published_at=datetime(2026, 12, 17, tzinfo=UTC)),
        Candidate(country="Sweden", title="Riksbank holds rate", url="https://svt.se/a",
                  source="SVT"),
        Candidate(country="Indonesia", title="Tax take climbs", url="https://antaranews.com/t",
                  source="ANTARA"),
    ]


def test_the_prompt_lists_ids_and_never_links():
    payload = story_ids.prompt_payload(_candidates())
    assert [item["id"] for item in payload] == ["c1", "c2", "c3"]
    assert all("url" not in item for item in payload)
    assert "news.google.com" not in json.dumps(payload)
    assert payload[0]["source"] == "Reuters"


def test_resolve_puts_back_source_and_links_and_drops_unknown_ids():
    story = {"headline": "H", "summary": "S", "highlights": [], "label": "MONEY",
             "topic_key": "riksbank", "id": "C1 ", "source_ids": ["c2", "c1", "c99"]}
    out = story_ids.resolve({"sweden": {"lead": story, "stories": [], "quick_hits": []}},
                            _candidates())
    lead = out["sweden"]["lead"]
    assert lead["url"] == LONG + "a" and lead["source"] == "Reuters"
    assert lead["source_links"] == [
        {"source": "Reuters", "url": LONG + "a"},
        {"source": "SVT", "url": "https://svt.se/a"},
    ]
    assert "id" not in lead and "source_ids" not in lead

    lost = story_ids.resolve({**story, "id": "c42", "source_ids": []}, _candidates())
    assert lost["url"] == "" and lost["source_links"] == []


def test_payloads_with_links_pass_through_unchanged():
    old = {"headline": "H", "url": "https://svt.se/a", "source": "SVT", "source_links": []}
    assert story_ids.resolve(old, _candidates()) == old


def _story(sid, headline, extra=()):
    return {"headline": headline, "summary": "A summary with a new fact, 12 seats.",
            "highlights": [], "label": "MONEY", "topic_key": headline.lower(),
            "id": sid, "source_ids": list(extra)}


def test_an_edition_written_with_ids_validates_to_real_links():
    candidates = _candidates()
    payload = {
        "edition_date": "2026-12-17", "date_label": "x", "subject": "s", "preview_text": "p",
        "setup": "**Hi.** There.",
        "sweden": {"lead": _story("c1", "Riksbank holds at 2%", ["c2"]),
                   "stories": [], "quick_hits": []},
        "indonesia": {"lead": _story("c3", "Tax take climbs"), "stories": [], "quick_hits": []},
    }
    edition = validate_edition(
        edition_from_dict(story_ids.resolve(payload, candidates)), candidates
    )
    assert edition.sweden.lead.url == LONG + "a"
    assert [link.source for link in edition.sweden.lead.source_links] == ["Reuters", "SVT"]
    assert edition.indonesia.lead.url == "https://antaranews.com/t"


def test_standard_prompt_lists_nusantara_picks_by_id():
    candidates = _candidates()
    picks = Picks("2026-12-17", [Pick("lead", "Pajak naik", "tax", ["https://antaranews.com/t"])],
                  [])
    text = alignment_prompt(picks, story_ids.ids_by_url(candidates))
    assert '"candidate_ids": ["c3"]' in text and "antaranews" not in text

    prompt = editor._standard_prompt(candidates, date(2026, 12, 17), picks)
    assert "news.google.com" not in prompt and "antaranews.com" not in prompt


def test_big_plays_answer_with_ids(monkeypatch):
    candidates = [
        Candidate(country="Arizona", title="Chandler Hamilton wins 5A football title",
                  url=LONG + "hs", source="azcentral", summary="Hamilton beat Basha 28-21."),
    ]
    seen = {}

    def fake(**kwargs):
        seen["prompt"] = kwargs["prompt"]
        return {"items": [{"emoji": "🏈", "label": "Chandler Hamilton",
                           "text": "Hamilton won the 5A football title, beating Basha 28-21.",
                           "id": "c1"}]}

    monkeypatch.setattr(editor, "_generate_structured_output", fake)
    config = sports.BigPlaysConfig(feeds=[], max_items=3, about="Arizona")
    plays, dropped = sports.pick_big_plays(config, candidates, ["Suns"], api_key="k",
                                           model="m", day=date(2026, 12, 17))
    assert "news.google.com" not in seen["prompt"]
    assert [play.url for play in plays] == [LONG + "hs"] and not dropped
