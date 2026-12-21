"""Report-only domain observations; never a per-engine trial or quality score."""
from collections import Counter, defaultdict
import ipaddress
import re
from urllib.parse import urlsplit

SCOPE = "REPORTED_CRAWLER_OUTCOMES_ONLY_NOT_ENGINE_COMPARISON"
ENGINES = frozenset({"trafilatura", "readability", "beautifulsoup", "json-ld",
                     "pypdf", "plain-text", "playwright-offline"})


def hostname(url):
    """Use the original URL's exact host, not its path, userinfo or query."""
    try:
        parsed = urlsplit(url)
        if parsed.scheme.lower() not in ("http", "https") or parsed.username is not None:
            return None
        if parsed.password is not None or not parsed.hostname:
            return None
        _ = parsed.port
        host = parsed.hostname.rstrip(".").lower().encode("idna").decode("ascii")
        # Do not publish numeric IP addresses, local names, or arbitrary report strings.
        try:
            ipaddress.ip_address(host)
            return None
        except ValueError:
            pass
        if not (0 < len(host) <= 253 and "." in host and
                all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                    for label in host.split("."))):
            return None
        if host.endswith((".local", ".localhost", ".internal", ".lan", ".home", ".arpa")):
            return None
        return host
    except (ValueError, UnicodeError):
        return None


def engine_name(value):
    value = value.strip().lower()
    return value if value in ENGINES else "Unrecorded" if not value else "Other"


class DomainObservations:
    """Accumulate one observation per crawler URL per task, never reuse-only rows."""
    def __init__(self, method_available):
        self.method_available = method_available
        self.urls = {}

    def add(self, url, status, method):
        engine = engine_name(method) if self.method_available else "Unrecorded"
        observation = (status, engine)
        if url not in self.urls:
            self.urls[url] = observation
        elif self.urls[url] != observation:
            self.urls[url] = (status, "Conflicting")

    def result(self):
        domains = defaultdict(lambda: {"ReportedCrawlerUrls": 0, "ReportedSuccessfulCrawlerUrls": 0,
                                       "SelectedEngineCounts": Counter()})
        excluded = 0
        for url, (status, engine) in self.urls.items():
            host = hostname(url)
            if host is None:
                excluded += 1
                continue
            record = domains[host]
            record["ReportedCrawlerUrls"] += 1
            if status == "成功":
                record["ReportedSuccessfulCrawlerUrls"] += 1
                record["SelectedEngineCounts"][engine] += 1
        return {
            "Scope": SCOPE, "EngineFieldAvailable": self.method_available,
            "ExcludedCrawlerUrls": excluded,
            "ByDomain": [{"Domain": host, **data,
                          "SelectedEngineCounts": dict(sorted(data["SelectedEngineCounts"].items()))}
                         for host, data in sorted(domains.items())],
        }


def aggregate_domain_observations(items):
    """Sum task-scoped observations, without deduplication across tasks."""
    domains = defaultdict(lambda: {"ReportedCrawlerUrls": 0, "ReportedSuccessfulCrawlerUrls": 0,
                                   "SelectedEngineCounts": Counter()})
    reports = fields = excluded = 0
    for item in items:
        if not item:
            continue
        reports += 1
        fields += bool(item["EngineFieldAvailable"])
        excluded += item["ExcludedCrawlerUrls"]
        for row in item["ByDomain"]:
            data = domains[row["Domain"]]
            data["ReportedCrawlerUrls"] += row["ReportedCrawlerUrls"]
            data["ReportedSuccessfulCrawlerUrls"] += row["ReportedSuccessfulCrawlerUrls"]
            data["SelectedEngineCounts"].update(row["SelectedEngineCounts"])
    return {"Scope": SCOPE, "ReportsWithObservations": reports,
            "ReportsWithEngineField": fields, "ExcludedCrawlerUrls": excluded,
            "ByDomain": [{"Domain": host, **data,
                          "ReportedCrawlerSuccessRatePct": round(
                              100 * data["ReportedSuccessfulCrawlerUrls"] / data["ReportedCrawlerUrls"], 2),
                          "SelectedEngineCounts": dict(sorted(data["SelectedEngineCounts"].items()))}
                         for host, data in sorted(domains.items())]}
