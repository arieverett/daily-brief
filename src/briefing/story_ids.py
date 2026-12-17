"""Short story numbers instead of links in the editor's prompt and answer.

Google News links run 250-600 characters of random-looking text. Copying them back cost
most of the editor's writing time (Dec 17, 2026 dry runs: ~40 tokens/s, 7-8k tokens per
edition) and a mistyped character meant the story matched no candidate and was dropped
(1-2 stories per edition that day, including the standard edition's Riksbank lead).

So the prompt lists each candidate under an id ("c12") without its link, the editor
answers with ids, and ``resolve`` puts the real source and link back before the edition
is validated. An unknown id leaves the story without a link, and validation then drops
it (or rescues it by headline), exactly as an invented link always was.
"""

from __future__ import annotations

from typing import Any

from .models import Candidate

ID_PREFIX = "c"


def candidate_id(index: int) -> str:
    return f"{ID_PREFIX}{index + 1}"


def prompt_payload(candidates: list[Candidate]) -> list[dict[str, str]]:
    """The candidates as the editor sees them: an id instead of a link."""
    payload = []
    for index, candidate in enumerate(candidates):
        fields = candidate.prompt_dict()
        fields.pop("url", None)
        payload.append({"id": candidate_id(index), **fields})
    return payload


def ids_by_url(candidates: list[Candidate]) -> dict[str, str]:
    from .editorial import canonical_url_key  # local import: editorial imports collect

    ids: dict[str, str] = {}
    for index, candidate in enumerate(candidates):
        ids.setdefault(candidate.url, candidate_id(index))
        ids.setdefault(canonical_url_key(candidate.url), candidate_id(index))
    return ids


def _lookup(candidates: list[Candidate]) -> dict[str, Candidate]:
    return {candidate_id(index): candidate for index, candidate in enumerate(candidates)}


def _clean(value: Any) -> str:
    return str(value or "").strip().casefold()


def _resolve_story(story: dict[str, Any], by_id: dict[str, Candidate]) -> dict[str, Any]:
    out = {key: value for key, value in story.items() if key not in ("id", "source_ids")}
    primary = by_id.get(_clean(story.get("id")))
    links: list[dict[str, str]] = []
    for value in [story.get("id"), *(story.get("source_ids") or [])]:
        candidate = by_id.get(_clean(value))
        if candidate is not None and all(link["url"] != candidate.url for link in links):
            links.append({"source": candidate.source, "url": candidate.url})
    out["url"] = primary.url if primary else ""
    out["source"] = primary.source if primary else ""
    out["source_links"] = links[:4]
    return out


def resolve(payload: Any, candidates: list[Candidate]) -> Any:
    """Swap every story's ids for its candidate's source and link (in a copy).

    A story is any object with an ``id`` and ``source_ids``. Payloads already carrying
    links (tests, older answers) pass through unchanged.
    """
    by_id = _lookup(candidates)

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            if "id" in value and "source_ids" in value:
                return _resolve_story(value, by_id)
            return {key: walk(item) for key, item in value.items()}
        if isinstance(value, list):
            return [walk(item) for item in value]
        return value

    return walk(payload)


def resolve_url(value: Any, candidates: list[Candidate]) -> str:
    """One id (as the big plays pick uses) to its candidate's link; "" when unknown."""
    candidate = _lookup(candidates).get(_clean(value))
    return candidate.url if candidate else ""
