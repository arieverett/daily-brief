import json
from importlib.resources import files

from briefing.editorial import (
    EDITION_SCHEMA,
    INDONESIA_EDITION_SCHEMA,
    STORY_SCHEMA,
    clean_highlights,
)
from briefing.models import Story


def test_output_schema_has_no_unrendered_legacy_fields():
    assert "front_page" not in EDITION_SCHEMA["properties"]
    assert "front_page" not in INDONESIA_EDITION_SCHEMA["properties"]
    assert "why_it_matters" not in STORY_SCHEMA["properties"]
    assert "setup" in EDITION_SCHEMA["required"]
    assert "setup" in INDONESIA_EDITION_SCHEMA["required"]


def test_sample_fixture_uses_only_current_schema():
    sample_path = files("briefing").joinpath("data", "sample_edition.json")
    payload = json.loads(sample_path.read_text(encoding="utf-8"))

    assert "front_page" not in payload
    assert "bottom_line" not in payload
    assert "setup" in payload

    for country in ("sweden", "indonesia"):
        section = payload[country]
        stories = [section["lead"], *section.get("stories", []), *section.get("quick_hits", [])]
        assert all("why_it_matters" not in story for story in stories)


def test_highlights_are_optional_and_capped_at_three():
    highlights = STORY_SCHEMA["properties"]["highlights"]
    assert highlights["minItems"] == 0
    assert highlights["maxItems"] == 3


def test_cleanup_deduplicates_repeated_bullets():
    story = Story(
        headline="Bank changes policy",
        summary="The bank changed its lending policy after a board vote.",
        url="https://example.com/story",
        source="Example",
        label="MONEY",
        highlights=[
            "Applications will reopen on October 1 for small businesses.",
            "Applications will reopen on October 1 for small businesses.",
        ],
    )
    assert clean_highlights(story) == [
        "Applications will reopen on October 1 for small businesses."
    ]


def test_cleanup_drops_bullet_that_recaps_headline_and_summary():
    # Oct 7, 2026 edition: the bullet restated the headline with "solved" for "solving".
    story = Story(
        headline="Nobel chemistry prize awarded for 'mirror-image' molecules",
        summary=(
            "Sweden hosted one of the world's most predictable October moments: the Nobel Prize "
            "in Chemistry went to a pair credited with solving the mystery of ‘mirror image’ "
            "molecules."
        ),
        url="https://example.com/nobel",
        source="Reuters",
        label="NOBEL MOMENT",
        highlights=[
            "Prize went to a pair who solved the mystery of 'mirror image' molecules.",
            "The laureates will share the 11 million crown award.",
        ],
    )
    assert clean_highlights(story) == ["The laureates will share the 11 million crown award."]


def test_validate_strips_em_dashes():
    from briefing.editorial import strip_em_dashes

    assert strip_em_dashes("molecular handedness — the chemistry phrase") == (
        "molecular handedness, the chemistry phrase"
    )


def _sport_edition(lead_summary: str, speed_summary: str, speed_label: str = "SPORTS"):
    from briefing.models import Candidate, CountrySection, Edition

    def story(headline, summary, url, label="NEWS"):
        return Story(headline, summary, url, "X", label)

    candidates = [
        Candidate("Sweden", "Riksbank holds rates", "https://a.se/x", "Reuters"),
        Candidate("Sweden", "Metro line opens", "https://b.se/metro", "SVT"),
        Candidate("Sweden", "New rail timetable", "https://e.se/rail", "SVT"),
        Candidate("Sweden", "Museum reopens downtown", "https://g.se/museum", "SVT"),
        Candidate("Indonesia", "Jakarta floods", "https://c.id/floods", "AP"),
        Candidate("Indonesia", "Fuel subsidy trimmed", "https://d.id/fuel", "AP"),
        Candidate("Indonesia", "New commuter line", "https://f.id/train", "ANTARA"),
    ]
    edition = Edition(
        edition_date="2026-12-01",
        date_label="Tuesday, December 1",
        subject="Daily brief",
        preview_text="Preview",
        sweden=CountrySection(
            story("Riksbank holds rates", lead_summary, "https://a.se/x"),
            [],
            [
                story("Metro line opens", "A complete summary sentence.", "https://b.se/metro", "TRANSPORT"),
                story("Arizona State beats Montana", speed_summary, "https://e.se/rail", speed_label),
                story("New rail timetable", "A complete summary sentence.", "https://e.se/rail2", "TRANSPORT"),
            ],
        ),
        indonesia=CountrySection(
            story("Jakarta floods", "A complete summary sentence.", "https://c.id/floods"),
            [story("Fuel subsidy trimmed", "A complete summary sentence.", "https://d.id/fuel")],
            [story("New commuter line", "A complete summary sentence.", "https://f.id/train", "TRANSPORT")],
        ),
        setup="Setup",
    )
    return edition, candidates


def test_unnamed_sport_flags_label_only_and_signal_only_items():
    from briefing.editorial import unnamed_sport

    label_only = Story("Arizona State beats Montana", "Arizona State beat Montana behind rebounding dominance.", "u", "X", "SPORTS")
    signal_only = Story("Nuggets lose second straight", "Nikola Jokic posted 18 rebounds in Detroit.", "u", "X", "SOCIETY")
    named = Story("Arizona State men's basketball beats Montana", "A win.", "u", "X", "SPORTS")
    named_in_body = Story("Nuggets lose", "The Nuggets' basketball season hit a skid.", "u", "X", "SPORTS")
    not_sports = Story("Riksbank holds rates", "Rates held.", "u", "X", "MONEY")
    assert unnamed_sport(label_only)
    assert unnamed_sport(signal_only)
    assert not unnamed_sport(named)
    assert not unnamed_sport(named_in_body)
    assert not unnamed_sport(not_sports)


def test_strict_sport_raises_so_the_editor_regenerates():
    import pytest

    from briefing.editorial import validate_edition

    edition, candidates = _sport_edition("Rates held.", "Arizona State beat Montana behind rebounding dominance.")
    with pytest.raises(ValueError, match="never name the sport"):
        validate_edition(edition, candidates, strict_sport=True)


def test_last_attempt_drops_unnamed_sport_items_instead_of_failing():
    from briefing.editorial import unnamed_sport, validate_edition

    edition, candidates = _sport_edition("Rates held.", "Arizona State beat Montana behind rebounding dominance.")
    fixed = validate_edition(edition, candidates)
    hits = fixed.sweden.quick_hits
    assert hits and not any(unnamed_sport(item) for item in hits)
    assert all(item.headline != "Arizona State beats Montana" for item in hits)


def test_named_sport_speed_read_is_kept():
    from briefing.editorial import validate_edition

    edition, candidates = _sport_edition(
        "Rates held.", "Arizona State men's basketball beat Montana behind rebounding dominance."
    )
    fixed = validate_edition(edition, candidates, strict_sport=True)
    assert any(item.headline == "Arizona State beats Montana" for item in fixed.sweden.quick_hits)
