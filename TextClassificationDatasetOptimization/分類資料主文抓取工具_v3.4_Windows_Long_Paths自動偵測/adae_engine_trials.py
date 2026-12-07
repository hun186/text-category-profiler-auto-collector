"""Static HTML engine trial receipts. No body text, URLs or exception payloads."""
from dataclasses import asdict, dataclass, replace
import json
from time import perf_counter_ns

from adae_body_quality import assess_body

ENGINES = ("trafilatura", "readability", "beautifulsoup", "json-ld")


@dataclass(frozen=True)
class EngineTrial:
    engine: str
    outcome: str
    elapsed_us: int | None = None
    effective_chars: int = 0
    noise_chars: int = 0
    suspect: bool = False
    quality_reason: str = ""
    selected_static: bool = False


def run_trial(engine, extract, min_chars, blocked, *, available=True,
              propagate_unexpected=False):
    """Return a normalized candidate plus bounded, content-free trial metadata."""
    if engine not in ENGINES:
        raise ValueError("unknown static engine")
    if not available:
        return "", EngineTrial(engine, "UNAVAILABLE")
    start = perf_counter_ns()
    try:
        body = extract()
    except Exception as exc:
        if propagate_unexpected and not isinstance(exc, (ValueError, RecursionError)):
            raise
        return "", EngineTrial(engine, "ERROR", max(0, (perf_counter_ns()-start)//1000))
    elapsed = max(0, (perf_counter_ns()-start)//1000)
    if not body:
        return "", EngineTrial(engine, "EMPTY", elapsed)
    q = assess_body(body, min_chars)
    outcome = "BLOCKED" if blocked(body) else "USABLE" if q.usable else "REJECTED"
    return body, EngineTrial(engine, outcome, elapsed, q.effective_chars,
                             q.noise_chars, q.suspect, q.reason)


def serialize_trials(trials, selected):
    if not trials:
        return ""
    if len(trials) != len(ENGINES) or tuple(t.engine for t in trials) != ENGINES:
        raise ValueError("invalid static trial order")
    return json.dumps({"version": 1, "scope": "STATIC_HTML_EXTRACTION_ONLY",
                       "trials": [asdict(replace(t, selected_static=t.engine == selected))
                                  for t in trials]},
                      ensure_ascii=True, separators=(",", ":"))
