"""Weekly early warning for OpenAI model retirements.

OpenAI announces shutdowns about six months ahead on its deprecations page. This check
reads that page and the list of models the account can use, and reports when the model
the briefs write with (``OPENAI_MODEL`` or ``DEFAULT_MODEL``) is scheduled for shutdown
or already gone. The Model check workflow turns a report into a GitHub issue plus one
email to Ari, so the switch can be made calmly instead of on a morning with no brief.

    python -m briefing.modelcheck            # check; writes out/modelcheck/ on a problem
    python -m briefing.modelcheck email      # email the report written by the check
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .config import DEFAULT_MODEL
from .openai_models import newest_in_tier, tier_of

DEPRECATIONS_URL = "https://developers.openai.com/api/docs/deprecations.md"
OUT_DIR = Path("out/modelcheck")


@dataclass(frozen=True)
class Retirement:
    model: str
    shutdown: str
    replacement: str


def _cells(line: str) -> list[str]:
    cells = line.strip().strip("|").split("|")
    cleaned = []
    for cell in cells:
        cell = re.sub(r"<[^>]+>", "", cell)  # anchors like <a id="..."></a>
        cleaned.append(cell.replace("`", "").replace("*", "").strip())
    return cleaned


def parse_deprecations(markdown: str) -> list[Retirement]:
    """Every (model, shutdown date, replacement) row in the page's markdown tables."""
    rows: list[Retirement] = []
    lines = markdown.splitlines()
    header: list[str] | None = None
    for index, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            header = None
            continue
        cells = _cells(line)
        following = lines[index + 1] if index + 1 < len(lines) else ""
        if header is None:
            if re.fullmatch(r"\s*\|?[\s:|-]+\|?\s*", following) and "-" in following:
                header = [cell.lower() for cell in cells]
            continue
        if set("".join(cells)) <= set("-: "):
            continue  # separator row
        column = {name: i for i, name in enumerate(header)}
        shutdown_i = next((i for n, i in column.items() if "shutdown" in n), 0)
        model_i = next((i for n, i in column.items() if "model" in n), 1)
        replace_i = next((i for n, i in column.items() if "replacement" in n), None)
        if model_i >= len(cells):
            continue
        replacement = cells[replace_i] if replace_i is not None and replace_i < len(cells) else ""
        for name in re.split(r"[,\s]+(?:and\s+)?", cells[model_i]):
            name = name.strip("() ")
            if name:
                rows.append(Retirement(name, cells[shutdown_i], replacement))
    return rows


def fetch_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "DailyBrief/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", "replace")


def list_models(api_key: str) -> list[str]:
    from openai import OpenAI

    return [item.id for item in OpenAI(api_key=api_key, timeout=60).models.list()]


def build_report(
    model: str, retirements: list[Retirement] | None, available: list[str] | None
) -> tuple[str, str] | None:
    """(title, markdown body) when ``model`` needs replacing, else None."""
    scheduled = [r for r in (retirements or []) if r.model == model]
    missing = available is not None and model not in available
    if not scheduled and not missing:
        return None

    lines = []
    if missing:
        lines.append(
            f"**{model} is no longer available** from OpenAI for this account. The briefs "
            "are still sending: each run switches to a current model automatically and "
            "flags it on the run page. Make the switch permanent below."
        )
    if scheduled:
        r = scheduled[0]
        lines.append(f"OpenAI lists **{model}** for shutdown on **{r.shutdown}**.")
        if r.replacement:
            lines.append(f"OpenAI's recommended replacement: **{r.replacement}**.")
    newest = newest_in_tier(available or [], tier_of(model))
    if newest:
        lines.append(f"Newest model in the same tier on your account: **{newest[0]}**.")
    lines += [
        "",
        (
            "To switch: set the `OPENAI_MODEL` repository variable (Settings -> Secrets and "
            "variables -> Actions -> Variables), or change `DEFAULT_MODEL` in "
            "`src/briefing/config.py` and the fallback in "
            "`.github/workflows/send-newsletter.yml`. Close this issue once it's done."
        ),
        "",
        f"Source: {DEPRECATIONS_URL}",
    ]
    return f"OpenAI model {model} needs replacing", "\n\n".join(line for line in lines if line)


def check_command(_: argparse.Namespace) -> int:
    model = os.getenv("OPENAI_MODEL", "").strip() or DEFAULT_MODEL
    print(f"Configured model: {model}")

    retirements: list[Retirement] | None
    try:
        retirements = parse_deprecations(fetch_text(DEPRECATIONS_URL))
        print(f"Deprecations page: {len(retirements)} model rows read.")
        if not retirements:
            print("::warning title=Model check::Read no rows from OpenAI's deprecations page; "
                  "its layout may have changed.")
    except Exception as exc:  # noqa: BLE001 - the availability check still runs
        retirements = None
        print(f"::warning title=Model check::Couldn't read OpenAI's deprecations page: {exc}")

    available: list[str] | None = None
    api_key = os.getenv("OPENAI_API_KEY", "")
    if api_key:
        try:
            available = list_models(api_key)
            print(f"OpenAI lists {len(available)} models for this account.")
        except Exception as exc:  # noqa: BLE001
            print(f"::warning title=Model check::Couldn't list OpenAI models: {exc}")
    else:
        print("OPENAI_API_KEY not set; skipping the availability check.")

    report = build_report(model, retirements, available)
    if report is None:
        print(f"{model} is available and not scheduled for shutdown.")
        return 0
    title, body = report
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "title.txt").write_text(title, encoding="utf-8")
    (OUT_DIR / "body.md").write_text(body, encoding="utf-8")
    print(f"::warning title={title}::{body.splitlines()[0]}")
    return 0


def email_command(_: argparse.Namespace) -> int:
    from .delivery import post_resend

    title = (OUT_DIR / "title.txt").read_text(encoding="utf-8")
    body = (OUT_DIR / "body.md").read_text(encoding="utf-8").replace("**", "")
    api_key = os.getenv("RESEND_API_KEY", "")
    to_email = os.getenv("ALERT_TO_EMAIL", "")
    from_email = os.getenv("BRIEF_FROM_EMAIL", "")
    if not (api_key and to_email and from_email):
        print("Email not sent: RESEND_API_KEY, ALERT_TO_EMAIL, or BRIEF_FROM_EMAIL missing.")
        return 0
    recipients = [address.strip() for address in to_email.split(",") if address.strip()]
    post_resend(
        {"from": from_email, "to": recipients, "subject": f"🔧 Daily Brief: {title}",
         "text": body},
        api_key,
    )
    print(f"Emailed {', '.join(recipients)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OpenAI model retirement check")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("check")
    sub.add_parser("email")
    args = parser.parse_args(argv)
    return email_command(args) if args.command == "email" else check_command(args)


if __name__ == "__main__":
    sys.exit(main())
