from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

# Enough of an article to reach the names (businesses, teams, people) that often sit past the lede.
EXCERPT_MAX_CHARS = 2500


@dataclass(frozen=True)
class Candidate:
    """A trusted article candidate collected from a configured feed."""

    country: str
    title: str
    url: str
    source: str
    published_at: datetime | None = None
    summary: str = ""
    image_url: str = ""
    # Opening paragraphs of the article itself, when the publisher page could be read.
    excerpt: str = ""
    # Name of the configured feed that found it; used to keep every feed represented in the pool.
    feed: str = ""

    def prompt_dict(self) -> dict[str, str]:
        """Return only the fields the AI editor needs."""
        fields = {
            "country": self.country,
            "title": self.title,
            "source": self.source,
            "published_at": self.published_at.isoformat() if self.published_at else "unknown",
            "summary": self.summary[:900],
            "url": self.url,
        }
        if self.excerpt:
            fields["article_excerpt"] = self.excerpt[:EXCERPT_MAX_CHARS]
        return fields


@dataclass(frozen=True)
class SourceLink:
    source: str
    url: str


@dataclass(frozen=True)
class Story:
    """A rendered main story or speed-read item."""

    headline: str
    summary: str
    url: str
    source: str
    label: str = ""
    image_url: str = ""
    highlights: list[str] = field(default_factory=list)
    source_links: list[SourceLink] = field(default_factory=list)
    topic_key: str = ""


@dataclass(frozen=True)
class CountrySection:
    lead: Story
    stories: list[Story] = field(default_factory=list)
    quick_hits: list[Story] = field(default_factory=list)


@dataclass(frozen=True)
class ForecastDay:
    """One column of a forecast widget. Temperatures in the edition's unit, then the other."""

    date: str
    label: str
    icon: str
    high: int
    low: int
    high_alt: int = 0
    low_alt: int = 0
    rain_chance: int | None = None


@dataclass(frozen=True)
class CityForecast:
    """A featured city's widget (with `days`) or one cell of the other-cities grid."""

    name: str
    country: str
    day_label: str
    condition: str
    icon: str
    theme: str
    high: int
    low: int
    high_alt: int = 0
    low_alt: int = 0
    flag: str = ""
    rain_chance: int | None = None
    days: list[ForecastDay] = field(default_factory=list)
    # Short "tomorrow" marker for a grid cell whose day differs from the others.
    day_tag: str = ""


@dataclass(frozen=True)
class WeatherReport:
    unit: str  # the edition's main unit, "F" or "C"
    summary: str
    featured: list[CityForecast] = field(default_factory=list)
    around: list[CityForecast] = field(default_factory=list)
    # Said once in the grid title when every cell is for the same (non-today) day.
    around_note: str = ""
    topic: str = ""  # which rotating topic the write-up covers (for logs and tests)

    @property
    def alt_unit(self) -> str:
        return "C" if self.unit == "F" else "F"


@dataclass(frozen=True)
class Edition:
    edition_date: str
    date_label: str
    subject: str
    preview_text: str
    sweden: CountrySection
    indonesia: CountrySection
    setup: str
    weather: WeatherReport | None = None
    # Set only on the Sunday edition: the one topic every story explores.
    theme: str = ""

    def asdict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class IndonesiaEdition:
    edition_date: str
    date_label: str
    subject: str
    preview_text: str
    indonesia: CountrySection
    setup: str
    weather: WeatherReport | None = None
    # Set only on the Sunday edition: the one topic every story explores.
    theme: str = ""

    def asdict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Region:
    """One news section of a regional edition: a city and the state around it."""

    key: str  # schema/JSON key, e.g. "phoenix"
    name: str  # matches the `country` of this region's feeds and candidates
    state: str = ""
    emoji: str = ""
    focus: str = ""  # what the section covers, for the editor prompt

    @property
    def heading(self) -> str:
        return f"{self.name}, {self.state}" if self.state else self.name


@dataclass(frozen=True)
class RegionalProfile:
    """Branding and sections of a config-driven English edition (e.g. Two-Mile High)."""

    edition: str  # internal edition name: "us"
    title: str  # masthead and subject prefix, e.g. "Two-Mile High"
    kicker: str
    intro: str
    footer: str
    accent: str
    regions: list[Region] = field(default_factory=list)

    @property
    def region_names(self) -> list[str]:
        return [region.name for region in self.regions]


@dataclass(frozen=True)
class HistoryItem:
    """One "Today in history" line (Wikipedia's own summary of the event)."""

    year: int
    text: str
    url: str
    emoji: str = ""  # the region's emoji when the event is from one of its states

    @property
    def year_label(self) -> str:
        return f"{-self.year} BC" if self.year < 0 else str(self.year)


@dataclass(frozen=True)
class TeamLine:
    """One team on the Scoreboard: record and standing, plus the latest result and next game.

    Every figure comes from ESPN's data, never from the model.
    """

    emoji: str  # the sport
    team: str
    record: str = ""  # "6-3"
    standing: str = ""  # "2nd in NFC West"
    rank: str = ""  # "#12" for ranked college teams
    last: str = ""  # "W 27-17 vs Rams (Sun)", only when it's new since the last edition
    next: str = ""  # "Sun vs 49ers, 2:05 PM"
    url: str = ""


@dataclass(frozen=True)
class TeamGroup:
    name: str  # "Arizona"
    emoji: str
    teams: list[TeamLine] = field(default_factory=list)


@dataclass(frozen=True)
class BigPlay:
    """A "something crazy happened" item (high school, other sports), from a news story."""

    emoji: str
    label: str
    text: str
    url: str


@dataclass(frozen=True)
class SportsReport:
    groups: list[TeamGroup] = field(default_factory=list)
    big_plays: list[BigPlay] = field(default_factory=list)
    offseason: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not any(group.teams for group in self.groups) and not self.big_plays


@dataclass(frozen=True)
class RegionalEdition:
    edition_date: str
    date_label: str
    subject: str
    preview_text: str
    setup: str
    profile: RegionalProfile
    # In the profile's region order, keyed by Region.key.
    sections: dict[str, CountrySection] = field(default_factory=dict)
    weather: WeatherReport | None = None
    # The fun bonus at the end; empty when Wikipedia couldn't be reached.
    history: list[HistoryItem] = field(default_factory=list)
    # Scores, standings and big plays; None when the edition has no sports block or ESPN failed.
    sports: SportsReport | None = None
    # Set only on the Sunday edition: the one topic every story explores.
    theme: str = ""

    def named_sections(self) -> list[tuple[Region, CountrySection]]:
        return [
            (region, self.sections[region.key])
            for region in self.profile.regions
            if region.key in self.sections
        ]

    def asdict(self) -> dict[str, Any]:
        return asdict(self)


NewsletterEdition = Edition | IndonesiaEdition | RegionalEdition


def source_link_from_dict(value: dict[str, Any]) -> SourceLink:
    return SourceLink(source=value["source"], url=value["url"])


def story_from_dict(value: dict[str, Any]) -> Story:
    data = dict(value)
    data["source_links"] = [
        source_link_from_dict(item) for item in value.get("source_links", [])
    ]
    return Story(**data)


def country_from_dict(value: dict[str, Any]) -> CountrySection:
    return CountrySection(
        lead=story_from_dict(value["lead"]),
        stories=[story_from_dict(item) for item in value.get("stories", [])],
        quick_hits=[story_from_dict(item) for item in value.get("quick_hits", [])],
    )


def city_forecast_from_dict(value: dict[str, Any]) -> CityForecast:
    data = dict(value)
    data["days"] = [ForecastDay(**item) for item in value.get("days", [])]
    return CityForecast(**data)


def weather_from_dict(value: dict[str, Any] | None) -> WeatherReport | None:
    if not value:
        return None
    return WeatherReport(
        unit=value["unit"],
        summary=value.get("summary", ""),
        featured=[city_forecast_from_dict(item) for item in value.get("featured", [])],
        around=[city_forecast_from_dict(item) for item in value.get("around", [])],
        around_note=value.get("around_note", ""),
        topic=value.get("topic", ""),
    )


def edition_from_dict(value: dict[str, Any]) -> Edition:
    return Edition(
        edition_date=value["edition_date"],
        date_label=value["date_label"],
        subject=value["subject"],
        preview_text=value["preview_text"],
        sweden=country_from_dict(value["sweden"]),
        indonesia=country_from_dict(value["indonesia"]),
        setup=value["setup"],
        weather=weather_from_dict(value.get("weather")),
        theme=value.get("theme", ""),
    )


def indonesia_edition_from_dict(value: dict[str, Any]) -> IndonesiaEdition:
    return IndonesiaEdition(
        edition_date=value["edition_date"],
        date_label=value["date_label"],
        subject=value["subject"],
        preview_text=value["preview_text"],
        indonesia=country_from_dict(value["indonesia"]),
        setup=value["setup"],
        weather=weather_from_dict(value.get("weather")),
        theme=value.get("theme", ""),
    )
