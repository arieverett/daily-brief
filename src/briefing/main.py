"""Command-line entry point and newsletter pipeline orchestration."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import timing
from .alignment import alignment_report, load_picks, merge_candidates, write_picks
from .collect import (
    add_article_excerpts,
    add_article_images,
    add_indonesia_article_images,
    add_regional_article_images,
    collect_candidates,
)
from .config import DEFAULT_OUT_DIR, DEFAULT_SOURCES_PATH, Settings
from .delivery import is_sunday_edition, parse_clock, scheduled_send_time
from .editor import create_edition, create_indonesia_edition
from .history import build_history, load_history_config
from .models import (
    Candidate,
    Edition,
    IndonesiaEdition,
    NewsletterEdition,
    RegionalEdition,
    edition_from_dict,
)
from .reference import compare_to_reference
from .regional import create_regional_edition, load_profile
from .render import render_html, render_indonesia_text, render_regional_text, render_text
from .send import SendResult, send_email
from .sports import (
    big_plays_lookback,
    build_scoreboard,
    build_sports_report,
    collect_big_play_candidates,
    load_sports_config,
    pick_big_plays,
    scoreboard_report,
)
from .style_check import score_edition
from .sunday import LOOKBACK_HOURS as SUNDAY_LOOKBACK_HOURS
from .sunday import MAX_CANDIDATES as SUNDAY_MAX_CANDIDATES
from .sunday import create_sunday_edition
from .weather import build_weather, load_weather_config, write_weather_summary

COUNTRIES = ("Sweden", "Indonesia")
FRESH_STORY_TARGET = 3
EDITORIAL_POOL_TARGET = 12
# Last resort when even the direct-publisher backup feeds leave a country thin. Capped at
# 7 days so a slow news day can't put month-old stories into "today's" brief.
FALLBACK_LOOKBACK_HOURS = (168,)


def _annotate_error(label: str, exc: BaseException) -> None:
    """Surface the failure as a GitHub Actions annotation.

    Annotations show on the run page and through the API even when the raw job log
    can't be fetched, so the cause of a failed morning is visible at a glance.
    """
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    message = f"{type(exc).__name__}: {exc}"[:1500]
    # Workflow-command escaping so newlines and percent signs survive.
    message = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::error title={label} failed::{message}", flush=True)


def _annotate_warning(label: str, exc: BaseException) -> None:
    """A visible warning on the run page for something skipped, not failed."""
    message = f"{type(exc).__name__}: {exc}"
    print(f"  WARNING: {label} skipped: {message}", flush=True)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        escaped = message[:1500].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::warning title={label} skipped::{escaped}", flush=True)


def _annotate_notice(label: str, message: str) -> None:
    """What a best-effort step produced, readable on the run page without the raw log."""
    print(message, flush=True)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        escaped = message[:3000].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::notice title={label}::{escaped}", flush=True)


@contextmanager
def stage(label: str) -> Iterator[None]:
    """Log a pipeline stage with elapsed time and preserve the original exception."""
    started = time.monotonic()
    print(f"→ {label}...", flush=True)
    try:
        yield
    except Exception as exc:
        timing.record_stage(label, time.monotonic() - started, ok=False)
        print(f"✗ {label} failed after {time.monotonic() - started:.1f}s", flush=True)
        _annotate_error(label, exc)
        raise
    timing.record_stage(label, time.monotonic() - started)
    print(f"✓ {label} ({time.monotonic() - started:.1f}s)", flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate Daily Brief")
    parser.add_argument("--send", action="store_true", help="Send through Resend after generation")
    parser.add_argument(
        "--edition",
        choices=("standard", "indonesia", "us"),
        default="standard",
        help="Newsletter edition to generate",
    )
    parser.add_argument(
        "--sample",
        action="store_true",
        help="Render the bundled standard sample without network or API keys",
    )
    parser.add_argument("--sources", type=Path, default=DEFAULT_SOURCES_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument(
        "--indonesia-picks",
        type=Path,
        default=os.getenv("BRIEF_INDONESIA_PICKS") or None,
        help="Standard edition: today's Nusantara Daily picks to align the Indonesia section with",
    )
    return parser.parse_args()


def load_sample():
    sample_path = Path(__file__).with_name("data") / "sample_edition.json"
    return edition_from_dict(json.loads(sample_path.read_text(encoding="utf-8")))


def write_outputs(
    edition: NewsletterEdition,
    out_dir: Path,
    edition_name: str = "standard",
) -> tuple[Path, str, str]:
    html = render_html(edition)
    if isinstance(edition, RegionalEdition):
        text = render_regional_text(edition)
    elif edition_name == "indonesia":
        text = render_indonesia_text(edition)
    else:
        text = render_text(edition)

    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = "" if edition_name == "standard" else f"{edition_name}-"
    html_path = out_dir / f"{prefix}{edition.edition_date}.html"
    text_path = out_dir / f"{prefix}{edition.edition_date}.txt"
    html_path.write_text(html, encoding="utf-8")
    text_path.write_text(text, encoding="utf-8")
    return html_path, html, text


def edition_countries(edition_name: str, sources: Path | None = None) -> tuple[str, ...]:
    """The sections (countries or regions) an edition's candidate pool must fill."""
    if edition_name == "indonesia":
        return ("Indonesia",)
    if edition_name == "standard" or sources is None:
        return COUNTRIES
    profile = load_profile(sources)
    return tuple(profile.region_names) if profile else COUNTRIES


def country_counts(
    candidates: list[Candidate], countries: tuple[str, ...] = COUNTRIES
) -> dict[str, int]:
    return {
        country: sum(candidate.country == country for candidate in candidates)
        for country in countries
    }


def _relevant_counts(
    candidates: list[Candidate], edition_name: str, sources: Path | None = None
) -> list[int]:
    return list(country_counts(candidates, edition_countries(edition_name, sources)).values())


def candidate_pool_is_thin(
    candidates: list[Candidate], edition_name: str, sources: Path | None = None
) -> bool:
    """Keep enough choices for topic diversity even when only a few are ultimately published."""
    return min(_relevant_counts(candidates, edition_name, sources)) < EDITORIAL_POOL_TARGET


def backfill_candidates(
    sources: Path,
    candidates: list[Candidate],
    settings: Settings,
    edition_name: str,
) -> list[Candidate]:
    fresh_counts = country_counts(candidates, edition_countries(edition_name, sources))
    if min(_relevant_counts(candidates, edition_name, sources)) < FRESH_STORY_TARGET:
        print(
            "  Fresh-story target below 3, activating older-story fallback: "
            f"{fresh_counts}",
            flush=True,
        )

    if not candidate_pool_is_thin(candidates, edition_name, sources):
        return candidates

    for hours in FALLBACK_LOOKBACK_HOURS:
        print(f"  Expanding candidate lookback to {hours // 24} days", flush=True)
        candidates = asyncio.run(
            collect_candidates(sources, hours, max(settings.max_candidates, 60))
        )
        if not candidate_pool_is_thin(candidates, edition_name, sources):
            break
    return candidates


def edition_day(settings: Settings, now: datetime | None = None) -> date:
    """The day this edition is for: fixed by the workflow gate, else today locally."""
    if settings.edition_date:
        return date.fromisoformat(settings.edition_date)
    return (now or datetime.now(ZoneInfo(settings.timezone))).date()


def sunday_format(day: date, value: str | None = None) -> bool:
    """Sundays get the single-topic edition. BRIEF_FORMAT=sunday|daily overrides (test sends)."""
    value = (os.getenv("BRIEF_FORMAT", "") if value is None else value).strip().casefold()
    if value in ("sunday", "daily"):
        return value == "sunday"
    return is_sunday_edition(day)


def _generate_sunday_edition(
    args: argparse.Namespace,
    settings: Settings,
    day: date,
) -> tuple[NewsletterEdition, list[Candidate]]:
    with stage("Fetching the past week's news for the Sunday edition"):
        candidates = asyncio.run(
            collect_candidates(
                args.sources,
                SUNDAY_LOOKBACK_HOURS,
                max(settings.max_candidates, SUNDAY_MAX_CANDIDATES),
                sunday=True,
            )
        )
    countries = edition_countries(args.edition, args.sources)
    print(f"  Sunday candidate pool: {country_counts(candidates, countries)}", flush=True)

    with stage("Reading article text"):
        candidates = asyncio.run(add_article_excerpts(candidates))

    with stage("Writing the Sunday edition with OpenAI"):
        profile = load_profile(args.sources) if args.edition not in ("standard", "indonesia") else None
        edition = create_sunday_edition(
            candidates,
            edition_name=args.edition,
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            day=day,
            profile=profile,
        )
    _annotate_notice("Sunday theme", edition.theme)
    return edition, candidates


def delivery_time(settings: Settings, day: date, now: datetime | None = None) -> datetime | None:
    """Inbox time for automatic runs; None means send immediately.

    Manual revisions (which carry a delivery nonce) always go out immediately.
    """
    if settings.delivery_nonce or not settings.send_at:
        return None
    now = now or datetime.now(ZoneInfo(settings.timezone))
    if now.date() != day:
        return None
    return scheduled_send_time(now, parse_clock(settings.send_at))


def write_delivery_record(
    out_dir: Path,
    edition_name: str,
    day: date,
    result: SendResult,
) -> Path:
    record_dir = out_dir / "delivery"
    record_dir.mkdir(parents=True, exist_ok=True)
    path = record_dir / f"{edition_name}.json"
    path.write_text(
        json.dumps(
            {
                "edition": edition_name,
                "date": day.isoformat(),
                "message_id": result.message_id,
                "duplicate": result.duplicate,
                "scheduled_at": result.scheduled_at,
                "recorded_at": datetime.now(ZoneInfo("UTC")).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return path


def _generate_live_edition(
    args: argparse.Namespace,
    settings: Settings,
    day: date,
) -> tuple[NewsletterEdition, list[Candidate]]:
    with stage("Fetching news feeds"):
        candidates = asyncio.run(
            collect_candidates(args.sources, settings.lookback_hours, settings.max_candidates)
        )

    countries = edition_countries(args.edition, args.sources)
    fresh_counts = country_counts(candidates, countries)
    print(f"  Found {len(candidates)} usable fresh stories: {fresh_counts}", flush=True)
    candidates = backfill_candidates(args.sources, candidates, settings, args.edition)
    print(f"  Publishing candidate pool: {country_counts(candidates, countries)}", flush=True)

    with stage("Reading article text"):
        candidates = asyncio.run(add_article_excerpts(candidates))
    read = sum(1 for candidate in candidates if candidate.excerpt)
    print(f"  Article text found for {read} of {len(candidates)} candidates", flush=True)

    picks = None
    if args.edition == "standard" and getattr(args, "indonesia_picks", None):
        picks = load_picks(Path(args.indonesia_picks), day)
        if picks is not None:
            candidates = merge_candidates(candidates, picks)
            print(
                f"  Aligning Indonesia with Nusantara Daily's {len(picks.stories)} stories",
                flush=True,
            )

    with stage("Writing the edition with OpenAI"):
        profile = load_profile(args.sources) if args.edition not in ("standard", "indonesia") else None
        if profile is not None:
            edition = create_regional_edition(
                candidates,
                profile,
                settings.openai_api_key,
                settings.openai_model,
                day,
            )
        elif args.edition == "indonesia":
            edition = create_indonesia_edition(
                candidates,
                settings.openai_api_key,
                settings.openai_model,
                day,
            )
        else:
            edition = create_edition(
                candidates,
                settings.openai_api_key,
                settings.openai_model,
                day,
                picks=picks,
            )

    if isinstance(edition, IndonesiaEdition):
        # Saved for the standard edition, which runs after this one (see briefs.yml).
        try:
            path = write_picks(edition, candidates, args.out)
            print(f"  Saved today's picks for the standard edition: {path}", flush=True)
        except OSError as exc:
            _annotate_warning("Saving Nusantara Daily picks", exc)
    elif isinstance(edition, Edition) and picks is not None:
        _annotate_notice(
            "Indonesia vs Nusantara Daily",
            alignment_report(edition.indonesia, picks).text(),
        )
    return edition, candidates


def _add_images(
    edition: NewsletterEdition,
    candidates: list[Candidate],
    edition_name: str,
) -> NewsletterEdition:
    with stage("Fetching publisher images"):
        if isinstance(edition, RegionalEdition):
            return asyncio.run(
                add_regional_article_images(
                    edition,
                    candidates,
                    limit=8,
                    image_budget_seconds=45.0,
                )
            )
        if edition_name == "indonesia":
            return asyncio.run(
                add_indonesia_article_images(
                    edition,
                    candidates,
                    limit=6,
                    image_budget_seconds=45.0,
                )
            )
        return asyncio.run(
            add_article_images(
                edition,
                candidates,
                limit=10,
                image_budget_seconds=45.0,
            )
        )


def _add_weather(
    edition: NewsletterEdition,
    args: argparse.Namespace,
    settings: Settings,
    day: date,
) -> NewsletterEdition:
    """Attach the weather section. Best-effort: any failure leaves the edition as it was."""
    try:
        config = load_weather_config(args.sources)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        _annotate_warning("Weather", exc)
        return edition
    if config is None:
        return edition

    # Forecasts lead with the day the reader is in when the email lands.
    reader_time = delivery_time(settings, day) or datetime.now(ZoneInfo(settings.timezone))
    # Not `stage()`: that marks failures as errors, and a missing forecast isn't one.
    print("→ Fetching the weather...", flush=True)
    started = time.monotonic()
    # Every edition must carry the weather: build_weather falls back from Open-Meteo to MET
    # Norway to the last saved forecast. If even that fails the send still goes out, but
    # the run is flagged as an error rather than a quiet warning.
    try:
        data = build_weather(config, reader_time)
    except Exception as exc:  # noqa: BLE001 - the weather must never block the send
        timing.record_stage("Fetching the weather", time.monotonic() - started, ok=False)
        print(f"  ERROR: no weather section today: {type(exc).__name__}: {exc}", flush=True)
        _annotate_error("Weather missing", exc)
        return edition
    timing.record_stage("Fetching the weather", time.monotonic() - started)
    print(f"✓ Fetching the weather ({time.monotonic() - started:.1f}s)", flush=True)
    if data is None:
        print("  ERROR: no forecast for any featured city; no weather section", flush=True)
        _annotate_error("Weather missing", RuntimeError("no forecast for any featured city"))
        return edition

    with stage("Writing the weather"):
        summary = write_weather_summary(
            data,
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            language=config.language,
            day=day,
            about=config.about,
        )
    if not summary:
        print("  Weather write-up unavailable; showing forecasts only", flush=True)
    _annotate_notice(
        "Weather",
        "\n".join(
            [
                "Widgets: " + ", ".join(
                    f"{city.name} ({city.day_label.lower()}) {city.high}°/{city.low}°{config.unit}"
                    for city in data.report.featured
                ),
                f"Other cities: {len(data.report.around)}",
                f"Special topic: {data.report.topic or 'none'}",
                *data.notes,
                "Write-up: " + (summary or "none (forecasts only)"),
            ]
        ),
    )
    return replace(edition, weather=replace(data.report, summary=summary))


def _add_history(
    edition: NewsletterEdition, args: argparse.Namespace, day: date
) -> NewsletterEdition:
    """Attach the Today in history bonus. Best-effort: any failure leaves it out."""
    if not isinstance(edition, RegionalEdition):
        return edition
    try:
        config = load_history_config(args.sources)
        if config is None:
            return edition
        print("→ Fetching Today in history...", flush=True)
        started = time.monotonic()
        items = build_history(config, day)
        timing.record_stage("Fetching Today in history", time.monotonic() - started)
    except Exception as exc:  # noqa: BLE001 - a bonus section must never block the send
        _annotate_warning("Today in history", exc)
        return edition
    _annotate_notice(
        "Today in history",
        "\n".join(f"{item.emoji} {item.year_label}: {item.text}".strip() for item in items)
        or "No events picked",
    )
    return replace(edition, history=items)


def _add_sports(
    edition: NewsletterEdition, args: argparse.Namespace, settings: Settings, day: date
) -> NewsletterEdition:
    """Attach the Scoreboard. Best-effort: any failure leaves (part of) it out."""
    if not isinstance(edition, RegionalEdition):
        return edition
    try:
        config = load_sports_config(args.sources)
        if config is None:
            return edition
        print("→ Fetching scores and standings...", flush=True)
        started = time.monotonic()
        scoreboard = build_scoreboard(config, day)
        timing.record_stage("Fetching scores and standings", time.monotonic() - started)
    except Exception as exc:  # noqa: BLE001 - a bonus section must never block the send
        _annotate_warning("Scoreboard", exc)
        return edition
    _annotate_notice("Scoreboard", scoreboard_report(scoreboard) or "No teams")

    plays = []
    if config.big_plays:
        try:
            with stage("Picking the big plays"):
                candidates = collect_big_play_candidates(config.big_plays, big_plays_lookback(day))
                labels = [team.label for group in config.groups for team in group.teams]
                plays, dropped = pick_big_plays(
                    config.big_plays,
                    candidates,
                    labels,
                    api_key=settings.openai_api_key,
                    model=settings.openai_model,
                    day=day,
                )
            _annotate_notice(
                "Big plays",
                "\n".join(
                    [f"{len(candidates)} headlines; picked {len(plays)}"]
                    + [f"{play.emoji} {play.label}: {play.text}" for play in plays]
                    + [f"Dropped: {reason}" for reason in dropped]
                ),
            )
        except Exception as exc:  # noqa: BLE001
            _annotate_warning("Big plays", exc)
            plays = []
    report = build_sports_report(scoreboard, plays)
    return edition if report.empty else replace(edition, sports=report)


def main() -> None:
    args = parse_args()
    timing.reset()
    try:
        _run(args)
    finally:
        # Posted on failed runs too: where the time went matters most on a bad morning.
        if not args.sample:
            _annotate_notice("Timing", timing.report())


def _run(args: argparse.Namespace) -> None:
    settings: Settings | None = None

    if args.sample:
        if args.edition == "indonesia":
            raise SystemExit("The bundled sample is the standard two-country edition")
        edition: NewsletterEdition = load_sample()
    else:
        settings = Settings.from_env(require_delivery=args.send)
        day = edition_day(settings)
        print(f"  Edition date: {day.isoformat()}", flush=True)
        if sunday_format(day):
            # One theme, no Scoreboard or history: just the stories and the weather.
            edition, candidates = _generate_sunday_edition(args, settings, day)
            edition = _add_images(edition, candidates, args.edition)
            edition = _add_weather(edition, args, settings, day)
        else:
            edition, candidates = _generate_live_edition(args, settings, day)
            edition = _add_images(edition, candidates, args.edition)
            edition = _add_weather(edition, args, settings, day)
            edition = _add_sports(edition, args, settings, day)
            edition = _add_history(edition, args, day)
        _annotate_notice("House style", score_edition(edition).report())
        voice = compare_to_reference(edition)
        if voice:
            _annotate_notice("Voice vs Morning Brew", voice)

    with stage("Rendering the email"):
        html_path, html, text = write_outputs(edition, args.out, args.edition)
    print(f"  Saved {html_path}", flush=True)

    if args.send:
        assert settings is not None
        send_at = delivery_time(settings, day)
        label = f"Scheduling for {send_at:%H:%M %Z}" if send_at else "Sending"
        with stage(f"{label} through Resend"):
            result = send_email(
                api_key=settings.resend_api_key,
                from_email=settings.from_email,
                to_email=settings.to_email,
                subject=edition.subject,
                html=html,
                text=text,
                edition_date=edition.edition_date,
                edition_name=args.edition,
                delivery_nonce=settings.delivery_nonce,
                scheduled_at=send_at,
            )
        if result.duplicate:
            print(
                "  Resend already has today's edition under this key (an earlier run sent "
                "it); treating as delivered.",
                flush=True,
            )
        elif result.scheduled_at:
            print(f"  Resend message {result.message_id} will arrive at {send_at:%H:%M %Z}")
        else:
            print(f"  Sent message {result.message_id}", flush=True)
        record = write_delivery_record(args.out, args.edition, day, result)
        print(f"  Delivery record: {record}", flush=True)


if __name__ == "__main__":
    main()
