"""Read-only aggregation of reported static HTML engine trials, not verified benchmarks."""
from collections import Counter, defaultdict
import json
from taxonomy_review.adae_domain_observations import hostname

FIELD = "靜態引擎試驗JSON"
SCOPE = "REPORTED_STATIC_TRIALS_HEURISTIC_ONLY_NO_BODY_VERIFICATION"
ENGINES = ("trafilatura", "readability", "beautifulsoup", "json-ld")
OUTCOMES = frozenset(("UNAVAILABLE", "ERROR", "EMPTY", "BLOCKED", "REJECTED", "USABLE"))
REASONS = frozenset(("ACCESS_NOTICE", "INSUFFICIENT_BODY", "NAVIGATION_DOMINANT",
                     "MIXED_NAVIGATION", "BODY_CANDIDATE"))
FIELDS = frozenset(("engine", "outcome", "elapsed_us", "effective_chars", "noise_chars",
                   "suspect", "quality_reason", "selected_static"))
MAX_RECEIPT_CHARS = 8192
MAX_ELAPSED_US = 86_400_000_000
MAX_BODY_CHARS = 100_000_000


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate receipt key")
        result[key] = value
    return result


def _bounded_int(value, maximum):
    return type(value) is int and 0 <= value <= maximum


def parse_receipt(raw):
    """Validate the exact #54 v1 wire shape; unknown versions fail closed."""
    if not isinstance(raw, str) or not raw or len(raw) > MAX_RECEIPT_CHARS:
        raise ValueError("receipt size")
    value = json.loads(raw, object_pairs_hook=_unique_object)
    if (not isinstance(value, dict) or set(value) != {"version", "scope", "trials"}
            or type(value["version"]) is not int or value["version"] != 1
            or value["scope"] != "STATIC_HTML_EXTRACTION_ONLY"
            or not isinstance(value["trials"], list) or len(value["trials"]) != len(ENGINES)):
        raise ValueError("receipt shape/version")
    result = []
    for engine, t in zip(ENGINES, value["trials"]):
        if (not isinstance(t, dict) or set(t) != FIELDS or t["engine"] != engine
                or not isinstance(t["outcome"], str) or t["outcome"] not in OUTCOMES
                or not isinstance(t["quality_reason"], str)
                or not _bounded_int(t["effective_chars"], MAX_BODY_CHARS)
                or not _bounded_int(t["noise_chars"], MAX_BODY_CHARS)
                or type(t["suspect"]) is not bool or type(t["selected_static"]) is not bool):
            raise ValueError("invalid trial")
        outcome = t["outcome"]
        if outcome == "UNAVAILABLE":
            if t["elapsed_us"] is not None:
                raise ValueError("unavailable timing")
        elif not _bounded_int(t["elapsed_us"], MAX_ELAPSED_US):
            raise ValueError("invalid elapsed")
        if outcome in ("UNAVAILABLE", "ERROR", "EMPTY"):
            if (t["effective_chars"] or t["noise_chars"] or t["suspect"]
                    or t["quality_reason"] or t["selected_static"]):
                raise ValueError("noncandidate metrics")
        elif t["quality_reason"] not in REASONS:
            raise ValueError("invalid quality reason")
        elif outcome == "USABLE" and (t["quality_reason"] not in ("MIXED_NAVIGATION", "BODY_CANDIDATE")
                or t["suspect"] != (t["quality_reason"] == "MIXED_NAVIGATION")):
            raise ValueError("inconsistent usable trial")
        elif outcome == "REJECTED" and (t["quality_reason"] in ("MIXED_NAVIGATION", "BODY_CANDIDATE")
                or not t["suspect"]):
            raise ValueError("inconsistent rejected trial")
        result.append(t)
    candidates = [t for t in result if t["outcome"] in ("USABLE", "REJECTED", "BLOCKED")]
    if sum(t["selected_static"] for t in result) != bool(candidates):
        raise ValueError("selection count")
    return tuple(result)


def _empty():
    return {"ReportedTrials": 0, "Attempted": 0, "Usable": 0, "UsableNotSuspect": 0,
            "SelectedStatic": 0, "ElapsedUsTotal": 0, "UsableEffectiveCharsTotal": 0,
            "UsableNoiseCharsTotal": 0, "OutcomeCounts": Counter()}


def _add_trial(metrics, t):
    metrics["ReportedTrials"] += 1
    outcome = t["outcome"]
    metrics["OutcomeCounts"][outcome] += 1
    metrics["SelectedStatic"] += t["selected_static"]
    if outcome != "UNAVAILABLE":
        metrics["Attempted"] += 1
        metrics["ElapsedUsTotal"] += t["elapsed_us"]
    if outcome == "USABLE":
        metrics["Usable"] += 1
        metrics["UsableNotSuspect"] += not t["suspect"]
        metrics["UsableEffectiveCharsTotal"] += t["effective_chars"]
        metrics["UsableNoiseCharsTotal"] += t["noise_chars"]


def _rows(groups):
    rows = []
    for (domain, engine), m in sorted(groups.items()):
        a, u = m["Attempted"], m["Usable"]
        rows.append({"Domain": domain, "Engine": engine, **m,
                     "OutcomeCounts": dict(sorted(m["OutcomeCounts"].items())),
                     "ReportedUsableRatePct": round(100 * u / a, 2) if a else None,
                     "MeanExtractionMs": round(m["ElapsedUsTotal"] / a / 1000, 3) if a else None,
                     "MeanUsableEffectiveChars": round(m["UsableEffectiveCharsTotal"] / u, 2) if u else None,
                     "MeanUsableNoiseChars": round(m["UsableNoiseCharsTotal"] / u, 2) if u else None})
    return rows


class TrialObservations:
    def __init__(self, field_available):
        self.field_available = field_available
        self.urls = {}

    def add(self, url, acquisition, raw):
        if not self.field_available:
            return
        # Empty receipt is valid absence, not an engine failure. A conflicting
        # duplicate (including missing vs present) invalidates only this URL.
        try:
            current = ("MISSING", ()) if not raw else ("VALID", parse_receipt(raw))
            if raw and acquisition == "NotFetched":
                current = ("INVALID", ())
        except (ValueError, TypeError, RecursionError):
            current = ("INVALID", ())
        if url in self.urls and self.urls[url] != current:
            self.urls[url] = ("CONFLICTING", ())
        else:
            self.urls[url] = current

    def result(self):
        groups = defaultdict(_empty)
        status = Counter()
        for url, (state, receipt) in self.urls.items():
            domain = hostname(url)
            if state == "VALID" and domain is None:
                state = "EXCLUDED_HOST"
            status[state] += 1
            if state == "VALID":
                for t in receipt:
                    _add_trial(groups[(domain, t["engine"])], t)
        return {"Scope": SCOPE, "FieldAvailable": self.field_available,
                "ReceiptStatusCounts": dict(sorted(status.items())),
                "ByDomainAndEngine": _rows(groups)}


def aggregate_trials(items):
    groups = defaultdict(_empty)
    statuses = Counter()
    reports = fields = 0
    for item in items:
        if not item:
            continue
        reports += 1
        fields += item["FieldAvailable"]
        statuses.update(item["ReceiptStatusCounts"])
        for row in item["ByDomainAndEngine"]:
            m = groups[(row["Domain"], row["Engine"])]
            for key in m:
                if key == "OutcomeCounts":
                    m[key].update(row[key])
                else:
                    m[key] += row[key]
    return {"Scope": SCOPE, "ReportsConsidered": reports, "ReportsWithTrialField": fields,
            "ReceiptStatusCounts": dict(sorted(statuses.items())),
            "ByDomainAndEngine": _rows(groups)}
