"""Where a run's time and tokens went, for the "Timing" notice on the run page.

Raw job logs can't always be fetched, but notices can. Every pipeline stage and every
OpenAI request records itself here, and ``main`` posts ``report()`` at the end of the
run, whether it succeeded or not.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class ModelCall:
    label: str  # the schema name: daily_brief, weather_summary, big_plays...
    model: str
    seconds: float
    # Seconds until the first visible text arrived: queueing plus the model's hidden reasoning.
    first_text: float | None = None
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0  # includes reasoning tokens
    reasoning_tokens: int = 0
    service_tier: str = ""
    error: str = ""

    def line(self) -> str:
        head = f"{self.label} on {self.model or 'unknown model'}: {self.seconds:.1f}s"
        if self.error:
            return f"{head}, FAILED ({self.error})"
        parts = [head]
        if self.first_text is not None:
            parts.append(f"first text after {self.first_text:.1f}s")
        if self.input_tokens or self.output_tokens:
            cached = f" ({self.cached_tokens:,} cached)" if self.cached_tokens else ""
            visible = self.output_tokens - self.reasoning_tokens
            parts.append(f"read {self.input_tokens:,} tokens{cached}")
            parts.append(f"wrote {visible:,} + {self.reasoning_tokens:,} reasoning")
            writing = self.seconds - (self.first_text or 0.0)
            if visible > 0 and writing > 1:
                parts.append(f"{visible / writing:.0f} tokens/s while writing")
        if self.service_tier and self.service_tier != "default":
            parts.append(f"tier {self.service_tier}")
        return ", ".join(parts)


_lock = threading.Lock()
_started = time.monotonic()
_stages: list[tuple[str, float, bool]] = []
_calls: list[ModelCall] = []
_notes: list[str] = []


def reset() -> None:
    """Start a new run's record (also used by tests)."""
    global _started
    with _lock:
        _started = time.monotonic()
        _stages.clear()
        _calls.clear()
        _notes.clear()


def record_stage(label: str, seconds: float, ok: bool = True) -> None:
    with _lock:
        _stages.append((label, seconds, ok))


def record_call(call: ModelCall) -> None:
    with _lock:
        _calls.append(call)


def note(text: str) -> None:
    """Something worth seeing next to the timings: a regeneration, a dropped story."""
    with _lock:
        _notes.append(" ".join(str(text).split())[:400])


def calls() -> list[ModelCall]:
    with _lock:
        return list(_calls)


def notes() -> list[str]:
    with _lock:
        return list(_notes)


def _clock(seconds: float) -> str:
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes}m{rest:02d}s" if minutes else f"{rest}s"


def report() -> str:
    with _lock:
        total = time.monotonic() - _started
        stages, model_calls, run_notes = list(_stages), list(_calls), list(_notes)
    lines = [f"Total: {_clock(total)}"]
    if stages:
        lines.append("Stages:")
        lines += [
            f"  {label}: {seconds:.1f}s" + ("" if ok else " (failed)")
            for label, seconds, ok in stages
        ]
    if model_calls:
        spent = sum(call.seconds for call in model_calls)
        lines.append(f"OpenAI requests ({len(model_calls)}, {_clock(spent)} in total):")
        lines += [f"  {call.line()}" for call in model_calls]
    if run_notes:
        lines.append("Notes:")
        lines += [f"  {text}" for text in run_notes]
    return "\n".join(lines)
