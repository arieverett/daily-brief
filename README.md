# Daily Brief

Two personal morning newsletters: an English Sweden + Indonesia edition and a Bahasa Indonesia
edition for Ari's mom. They collect recent reporting, deduplicate overlapping coverage, ask an AI
editor to prioritize the news, run deterministic editorial quality gates, render responsive HTML
and plain-text editions, and send through Resend.

## What ships

Three editions, all at 6:00 AM New York time, every day (no edition on major holidays). On
Sundays each edition is a single-topic Sunday issue instead of the news roundup (see below):

- **Daily Brief** (`standard`, `config/sources.yml`): Sweden + Indonesia, to Ari.
- **Nusantara Daily** (`indonesia`, `config/indonesia_sources.yml`): Indonesia in Bahasa
  Indonesia, to Ari's mom and Ari.
- **Two-Mile High** (`us`, `config/us_sources.yml`): Phoenix, Arizona + Denver, Colorado, to Ari.
  Ends with a Scoreboard (pro and college records, standings, new results and next games from
  ESPN, plus "Big plays" from high school and other sports when something big happens; the
  `sports:` block, `src/briefing/sports.py`, preview with `python -m briefing.sports
  config/us_sources.yml`) and Today in history.
  Config-driven: its `edition:` block sets the branding and the regions (one news section each),
  and each feed's `country` names the region it fills. To add a city, add a region entry and a
  handful of feeds for it (the Feed check workflow then confirms the pool is big enough); the
  prompts, schema, layout, and images all follow the region list. Code: `src/briefing/regional.py`.

What each edition carries:

- One lead, concise explainers, and speed reads per country/region with one lead, concise explainers, and speed reads
- Morning Brew voice: a witty, expert "we" talking straight to "you", with hooks, bold run-ins
  (**Zoom out:**, **The catch:**), short paragraphs, and punny kickers, while staying data-forward
- Editorial preference for significance, authoritative sourcing, and economic/political context
- Optional bullets that must add new information instead of restating the summary
- Stricter Indonesia bullet filtering, with priority for unused counts, percentages, and currency data
- Exact, validated source links on every item
- Publisher article images when they can be fetched within the image time budget
- A weather card right after the setup (where Morning Brew puts Markets): side-by-side 5-day
  widgets (Stockholm + Jakarta; Bandung for Nusantara Daily) in °F and °C, a grid of other cities
  including New York, and a two-paragraph write-up: the day ahead plus one rotating special topic
  (vs normal, rain check, on this day, around the world, daylight, UV, air quality, El Niño,
  northern lights). Forecasts lead with tomorrow wherever it's past 15:00 when the email lands.
- A house-style scorecard for every edition on the run page (see `style_check.py`)
- Duplicate-send protection through retry-stable Resend idempotency keys
- Responsive HTML email plus a plain-text fallback
- Automated tests, linting, and a no-API sample renderer

## Production schedule

Both newsletters land at **6:00 AM America/New_York, Monday through Saturday**.

| When (ET) | What happens |
|---|---|
| 05:45 | An external scheduler calls the `workflow_dispatch` API for **Morning briefs** (`briefs.yml`). Each edition is generated, then handed to Resend with `scheduled_at` = 06:00, so it arrives at 6:00 on the dot. |
| 05:55 | If a backstop run is waiting, it sends any edition that still has no delivery record. |
| until 15:00 | Hourly backstop runs (`briefs-backstop.yml`) send anything still missing, immediately. After 15:00 a morning brief is too stale to send automatically. |

GitHub's own cron is **not** the primary trigger because it runs very late for this repo: in
September 2026 the 06:07 cron started between 10:21 AM and 2:05 PM and sometimes not at all.
The backstop therefore polls hourly from 8:17 PM the evening before; each poll exits in seconds
unless it lands inside the 05:00–15:00 window.

Every successful automatic send uploads a `delivered-<edition>-<date>` artifact. All runs check
that record before generating, and each edition's sends are serialized, so the primary and
backstop can overlap without sending twice. Resend's per-edition, per-day idempotency key is a
second, independent guard. Each edition skips its major holidays (`holidays()` in
`src/briefing/delivery.py`; a forced manual run still sends): the standard edition and Two-Mile
High skip New Year's Day, Memorial Day, Independence Day, Labor Day, Thanksgiving and Christmas
Day; Nusantara Daily skips Tahun Baru, Imlek, Nyepi, both days of Idulfitri, Iduladha, 17 Agustus
and Natal. The moon-based Indonesian dates come from each year's SKB 3 Menteri list; add the next
year to `INDONESIA_MOVING_HOLIDAYS` when it's published (usually September; the gate warns from
October if it's missing).

## Sunday edition

On Sundays there's no news roundup. Like Morning Brew's Sunday issue, each edition picks one
cultural or lifestyle theme that's having a moment (arts, gaming, athletics, schools, local
politics, food, the outdoors...) and tells it in 3-5 stories per section, each specific to that
section's place: Sweden and Indonesia, Indonesia, or Arizona and Colorado. Stories come from the
past week of the regular feeds plus each sources file's `sunday_feeds`. The weather stays; Speed
reads, the Scoreboard and Today in history don't run. Code: `src/briefing/sunday.py`. To preview
it on another day, run *Morning briefs* with `format: sunday` (and `force`).

If an automatic send fails, Ari gets one alert email per edition per day with a link to the run.

### External trigger setup (once)

1. **Token.** GitHub → Settings → Developer settings → Fine-grained personal access tokens →
   *Generate new token*. Repository access: *Only select repositories* → `daily-brief`.
   Permissions: **Actions: Read and write** (nothing else). Pick the longest expiry you're comfortable
   with and set a calendar reminder to rotate it.
2. **Scheduler.** Create a free account at [cron-job.org](https://cron-job.org) and add a cron job:
   - URL: `https://api.github.com/repos/arieverett/daily-brief/actions/workflows/briefs.yml/dispatches`
   - Schedule: custom, **05:45**, Monday–Saturday, time zone **America/New_York**
   - Advanced → Request method **POST**, headers
     `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`,
     `X-GitHub-Api-Version: 2022-11-28`, request body `{"ref":"main"}`
   - Notifications: turn on *notify on failure* (catches an expired token).
   - Use *Test run* once: GitHub answers **204** and a *Morning briefs* run appears. On a day that
     already went out, that run just logs "already delivered" and skips.

Any scheduler that can send that POST works the same way.

### Manual runs

- **Send whatever hasn't gone out today:** Actions → *Morning briefs* → *Run workflow*.
- **Re-send a revision / test a change:** same, with *force* ticked (sends immediately, doesn't
  count as the day's delivery). The Indonesia edition also goes to its recipient.
- Committing a change to `.github/run-briefs-now` behaves like a normal (unforced) manual run.

### Secrets

The delivery workflows need these repository secrets:

| Secret | Value |
|---|---|
| `OPENAI_API_KEY` | OpenAI API key with billing enabled |
| `RESEND_API_KEY` | Resend sending API key |
| `BRIEF_TO_EMAIL` | Ari's destination email address (also receives failure alerts) |
| `INDONESIA_BRIEF_TO_EMAIL` | Recipient for Nusantara Daily |
| `BRIEF_FROM_EMAIL` | Verified sender, e.g. `Daily Brief <news@dailybrief.example.com>` |

The model can be changed with the `OPENAI_MODEL` repository variable. Production falls back to
`gpt-6.1-terra` when the variable is not set. (`gpt-5-mini` was shut down by OpenAI on
Dec 11, 2026; check https://platform.openai.com/docs/deprecations before picking another.)

### When OpenAI retires a model

- **During a run:** if OpenAI answers `model_not_found`, the run switches to the newest model
  in the same tier that the account can use (e.g. `gpt-6.1-terra` -> the newest `gpt-X.Y-terra`),
  then to `OPENAI_FALLBACK_MODELS` (repository variable, comma-separated; default
  `gpt-6.1-terra,gpt-6-luna`). The edition still sends and the run page shows a yellow
  "OpenAI model replaced" warning. A model that rejects the `reasoning` setting is retried
  without it. Code: `src/briefing/openai_models.py`.
- **Ahead of time:** the **Model check** workflow runs every Monday. It reads OpenAI's
  deprecations page and the account's model list; if the briefs' model is scheduled for
  shutdown or already gone, it opens a GitHub issue and emails `BRIEF_TO_EMAIL` once (quiet
  while the issue stays open). Switch models by setting `OPENAI_MODEL`, then close the issue.

## Run locally

Install [uv](https://docs.astral.sh/uv/), then:

```bash
uv sync --extra dev        # exact versions from uv.lock, plus pytest and ruff
cp .env.example .env
```

Export the variables from `.env`, then:

```bash
# Render the bundled standard design sample without network/API keys
uv run python -m briefing --sample

# Generate a live standard edition without sending
uv run python -m briefing

# Generate and send the standard edition
uv run python -m briefing --send

# Generate and send Nusantara Daily
uv run python -m briefing --edition indonesia --sources config/indonesia_sources.yml --send

# Generate and send Two-Mile High (Phoenix + Denver)
uv run python -m briefing --edition us --sources config/us_sources.yml --send
```

Generated HTML and text files are written to `out/`.

## Pipeline

1. **Collect:** pull recent stories from the configured feeds concurrently. Google News searches
   are the primary source; direct publisher RSS feeds (`tier: backup`) are fetched alongside them.
   The run log and job summary list any feed that failed.
2. **Normalize:** clean titles, enforce trusted-source lists, and collapse near-duplicate coverage.
3. **Recover:** aim for at least twelve candidates per relevant country. If the Google News
   searches come back thin (or fail), top up from the direct publisher feeds marked
   `tier: backup`. Only if that is still short, widen the lookback to 7 days (never further, so
   old stories can't pose as today's news).
4. **Edit:** send the candidate metadata to OpenAI using strict structured output. The model chooses
   the lead, secondary stories, speed reads, setup, subject, and preview text.
5. **Validate:** snap every generated URL back to a real candidate, reject invented sources, merge
   duplicate topics, remove recap bullets, and backfill speed reads from unused candidate topics
   when needed.
6. **Enrich:** fetch publisher social images concurrently under a fixed time budget, with RSS images
   as the fallback.
7. **Weather:** fetch forecasts from Open-Meteo (free, no key) for the cities in the edition's
   `weather:` config block, calibrate climate history (ERA5, cached per city and year) against
   the forecast model, gather the special topics that have data today (NOAA for El Niño and
   aurora), pick one (weighted toward newsworthy ones, never yesterday's), and have the editor
   write the day ahead plus that topic. Any number in that summary that isn't in the data
   triggers one rewrite, then the summary is dropped. Every edition must carry the weather: if
   Open-Meteo is unreachable the forecast comes from MET Norway (api.met.no, which needs each
   city's `timezone` in the config), and failing that from the last good forecast an earlier
   run saved (`.cache/forecast`, kept between runs by the Actions cache). Climate comparisons
   and Open-Meteo-only topics are skipped during an outage. Only if all three fail does the
   edition go out without weather, and the run is flagged with a "Weather missing" error.
8. **Render:** build one responsive email template and the edition-specific plain-text fallback.
9. **Send:** deliver through Resend, scheduled for 06:00 when the run finishes early. Transient
   Resend errors are retried with the same idempotency key. That key is stable per edition and
   day, so if an earlier run already sent today's edition Resend refuses the copy and the run
   records it as delivered. Forced revisions get a unique workflow-run nonce so they can still be
   sent intentionally.

## Code map

- `src/briefing/collect.py` — feed collection, deduplication, Google News URL resolution, images
- `src/briefing/editor.py` — OpenAI request orchestration and date/localization prompt setup
- `src/briefing/editorial.py` — schemas, newsroom style guide, source validation, quality gates
- `src/briefing/models.py` — current newsletter data model and structured-output parsing
- `src/briefing/render.py` — cached Jinja template rendering and plain-text output
- `src/briefing/send.py` — recipient parsing, Resend delivery, retries, and duplicate handling
- `src/briefing/delivery.py` — delivery window, delivery records, and failure alerts (stdlib only;
  the workflows run it before installing dependencies)
- `src/briefing/weather.py` — forecasts, climate comparisons, and the weather write-up
- `src/briefing/weather_topics.py` — the rotating special topics and how one is picked
- `src/briefing/style_check.py` — the daily house-style scorecard shown on the run page
  (`python -m briefing.weather config/sources.yml` prints what a morning run would show)
- `src/briefing/templates/newsletter.html` — email-safe responsive presentation
- `src/briefing/feedcheck.py` — checks every configured feed and the resulting candidate pool
- `config/sources.yml` — standard Sweden + Indonesia source discovery
- `config/indonesia_sources.yml` — Nusantara Daily source discovery
- `uv.lock` — exact dependency versions (with hashes) used in production and CI
- `.github/workflows/feed-check.yml` — runs the feed check when sources change, or on demand
- `.github/dependabot.yml` — weekly grouped dependency update PRs
- `.github/workflows/briefs.yml` — primary trigger (external 05:45 dispatch, manual runs)
- `.github/workflows/briefs-backstop.yml` — hourly GitHub cron safety net
- `.github/workflows/send-newsletter.yml` — shared guard, generation, delivery record, and alert

## Maintenance

- **Dependency updates:** Dependabot opens one grouped PR per week for Python packages and one
  for GitHub Actions (minor and patch versions only). The Test workflow runs on each, including
  a contract test of the OpenAI SDK request/response shape; merge when green. Production keeps
  the locked versions until you merge. Major versions are ignored on purpose, since tests can't
  exercise the real OpenAI API or the delivery workflows; upgrade those deliberately with
  `uv lock --upgrade-package <name>` and a manual test send.
- **Feeds:** after editing `config/*.yml`, the Feed check workflow fetches every feed from
  GitHub's network. Dead feeds show as warnings; a country left with fewer than 6 usable stories
  fails the check. You can also run it from the Actions tab at any time.
- **Weather cities:** edit the `weather:` block at the bottom of `config/sources.yml` or
  `config/indonesia_sources.yml` (featured cities get a widget and climate comparisons; `around`
  cities get a grid cell; `topics` lists the special topics that edition rotates through). The Feed check workflow then fetches them all from GitHub.
- **Morning Brew references:** when a new reference issue comes in, run
  `python -m briefing.reference add issue.eml`. It stores only numbers (sentence and paragraph
  length, run-in rate, asides, questions, figures, contractions) in
  `src/briefing/data/style_reference.json`, never the issue's text. Every run posts a
  "Voice vs Morning Brew" notice comparing that day's edition with the reference averages, next
  to the "House style" scorecard; use both to tune the prompts in `editor.py`/`editorial.py`.
- **Past editions:** each run that generated a brief keeps the HTML and text for 90 days under
  Actions → the run → Artifacts (`edition-<edition>-<date>`).

## Editorial guardrails

- Facts must come from candidate metadata. The model may synthesize coverage, not invent details.
- The news event is the unit of a story; multiple outlet URLs about the same event do not get
  multiple newsletter slots.
- Main-story bullets are optional. **Zero bullets is better than a redundant bullet.**
- Indonesia bullets receive an additional post-generation novelty check. Reused paragraph numbers
  and paraphrased recap bullets are removed automatically.
- Speed reads must use distinct topics and link to the underlying article.
- Source names live in the source row, not in prose such as "according to Reuters."
- Serious stories stay serious. About one clever moment per story, and wit only reframes real facts;
  it never invents a detail to land a joke.
- "We" is the editors' voice for explaining and judging what matters. It never claims reporting the
  newsletter didn't do.
- No em dashes, by house rule.
- The only markup the editor may use is `**bold**` for a run-in at the start of a paragraph, plus blank
  lines between paragraphs. The renderer escapes everything else.
- The voice lives in `ENGLISH_VOICE_GUIDANCE` / `INDONESIA_VOICE_GUIDANCE` (`editor.py`) and the writing
  rules in `editorial.py`.

## Reliability notes

- The edition date comes from the workflow, not the AI editor, so duplicate protection can't be
  thrown off by a model writing the date differently.
- If the editor returns output that can't be parsed or validated, it is regenerated once.
- Feed failures are tolerated individually, and every run lists the failed feeds in its log and
  job summary.
- If Google News is thin, failing, or blocked, direct publisher feeds top each country up to 12
  candidates. Older coverage is only used as a last resort, and never beyond 7 days.
- Production installs exact versions from `uv.lock`, and delivery jobs run on a pinned
  runner image (`ubuntu-24.04`), so nothing changes underneath a morning run unexpectedly.
- The editor needs at least six candidate stories per relevant country after fallback so it can fill
  the minimum structured edition without recycling topics.
- Image failures never block delivery; the newsletter can send with RSS images or no image.
- Both editions and both triggers use the same reusable delivery workflow, preventing drift.
- The GitHub test workflow runs Ruff, Pytest, and a full sample render on code/config changes;
  marker-only delivery commits are ignored.
