"""Offline, read-only holdout replay; no strategy activation or semantic claim."""
from collections import Counter, defaultdict
from pathlib import Path
import argparse
import json

from taxonomy_review.adae_history import read_archived_report
from taxonomy_review.adae_domain_observations import hostname

SCOPE = "OFFLINE_SHADOW_REPLAY_REPORTED_HEURISTIC_NOT_LIVE_OR_SEMANTIC"
MIN_SAMPLES = 30
MIN_PARITY_PCT = 95
MAX_ARCHIVES = 40
MAX_UNIQUE_URLS = 200_000
CANDIDATE_OUTCOMES = ("USABLE", "REJECTED", "BLOCKED")


def rank(t):
    # The producer ranks access blocking independently from BodyQuality.usable.
    # BLOCKED overrides outcome but retains the underlying quality reason.
    body_usable = t["quality_reason"] in ("BODY_CANDIDATE", "MIXED_NAVIGATION")
    return (t["outcome"] != "BLOCKED", body_usable,
            not t["suspect"], t["effective_chars"] - t["noise_chars"],
            t["effective_chars"], t["engine"] == "trafilatura")


def clean(t):
    return t["outcome"] == "USABLE" and not t["suspect"]


def selected(receipt):
    candidates = [t for t in receipt if t["outcome"] in CANDIDATE_OUTCOMES]
    if not candidates:
        return None
    actual = next(t for t in candidates if t["selected_static"])
    if rank(actual) != max(map(rank, candidates)):
        raise ValueError("reported selection differs from v1 ranking")
    return actual


def quality_rank(t):
    # Exclude the deterministic engine tie-breaker from quality comparison.
    return rank(t)[:-1]


class Training:
    def __init__(self):
        self.seen = set()
        self.groups = defaultdict(dict)
        self.counts = Counter()

    def observe(self, urls, observations):
        for url in urls:
            if url in self.seen:
                self.counts["DUPLICATE_TRAIN_URL"] += 1
                continue
            self.seen.add(url)
            if len(self.seen) > MAX_UNIQUE_URLS:
                raise ValueError("training URL budget")
            state, receipt = observations.get(url, ("MISSING", ()))
            domain = hostname(url)
            if state != "VALID" or domain is None:
                self.counts[state if state != "VALID" else "EXCLUDED_HOST"] += 1
                continue
            try:
                baseline = selected(receipt)
            except ValueError:
                self.counts["INVALID_RANK"] += 1
                continue
            self.counts["VALID"] += 1
            for t in receipt:
                m = self.groups[domain].setdefault(t["engine"], Counter())
                m["samples"] += 1
                if t["outcome"] != "UNAVAILABLE":
                    m["attempts"] += 1
                    m["elapsed_us"] += t["elapsed_us"]
                if clean(t) and baseline is not None and quality_rank(t) == quality_rank(baseline):
                    m["clean_parity"] += 1

    def profiles(self):
        result = {}
        for domain, engines in self.groups.items():
            eligible = []
            for name, m in engines.items():
                n = m["samples"]
                if (n >= MIN_SAMPLES and m["attempts"] == n
                        and m["clean_parity"] * 100 >= MIN_PARITY_PCT * n):
                    eligible.append((m["elapsed_us"] / n, name, m))
            if eligible:
                _, name, m = min(eligible, key=lambda x: (x[0], x[1]))
                result[domain] = {"Engine": name, "TrainingSamples": m["samples"],
                                  "TrainingCleanParity": m["clean_parity"],
                                  "TrainingMeanExtractionMs": round(m["elapsed_us"] / m["samples"] / 1000, 3)}
        return result


def _metrics():
    return Counter()


class Holdout:
    def __init__(self, training):
        self.training = training
        self.profiles = training.profiles()
        self.seen = set()
        self.counts = Counter()
        self.groups = defaultdict(_metrics)

    def observe(self, urls, observations):
        for url in urls:
            if url in self.seen:
                self.counts["DUPLICATE_HOLDOUT_URL"] += 1
                continue
            self.seen.add(url)
            if len(self.seen) > MAX_UNIQUE_URLS:
                raise ValueError("holdout URL budget")
            if url in self.training.seen:
                self.counts["TRAIN_URL_OVERLAP"] += 1
                continue
            state, receipt = observations.get(url, ("MISSING", ()))
            domain = hostname(url)
            if state != "VALID" or domain is None:
                self.counts[state if state != "VALID" else "EXCLUDED_HOST"] += 1
                continue
            try:
                baseline = selected(receipt)
            except ValueError:
                self.counts["INVALID_RANK"] += 1
                continue
            self.counts["VALID"] += 1
            profile = self.profiles.get(domain)
            m = self.groups[domain]
            m["Evaluated"] += 1
            elapsed = sum(t["elapsed_us"] for t in receipt if t["outcome"] != "UNAVAILABLE")
            m["BaselineExtractionUs"] += elapsed
            m["BaselineAttempts"] += sum(t["outcome"] != "UNAVAILABLE" for t in receipt)
            if profile is None:
                m["NoProfileFullScan"] += 1
                continue
            predicted = next(t for t in receipt if t["engine"] == profile["Engine"])
            if not clean(predicted) or baseline is None:
                m["FallbackFullScan"] += 1
                continue
            m["HypotheticalEarlyStop"] += 1
            m["EstimatedAvoidedExtractionUs"] += elapsed - predicted["elapsed_us"]
            m["EstimatedAvoidedAttempts"] += sum(t["outcome"] != "UNAVAILABLE" for t in receipt) - 1
            if quality_rank(predicted) == quality_rank(baseline):
                m["EqualHeuristicRank"] += 1
            else:
                m["LowerHeuristicRank"] += 1
                m["EffectiveCharsDifferenceOnLowerRank"] += predicted["effective_chars"] - baseline["effective_chars"]

    def result(self):
        names = ("Evaluated", "BaselineExtractionUs", "BaselineAttempts",
                 "NoProfileFullScan", "FallbackFullScan", "HypotheticalEarlyStop",
                 "EstimatedAvoidedExtractionUs", "EstimatedAvoidedAttempts",
                 "EqualHeuristicRank", "LowerHeuristicRank", "EffectiveCharsDifferenceOnLowerRank")
        def metrics(m):
            result = {k:m[k] for k in names}
            elapsed = m["BaselineExtractionUs"]
            result["EstimatedExtractionTimeSavedPct"] = round(100*m["EstimatedAvoidedExtractionUs"]/elapsed,2) if elapsed else None
            return result
        total = Counter()
        for m in self.groups.values():
            total.update(m)
        return {"Scope": SCOPE, "StrategyActivated": False,
                "TrainingMinSamples": MIN_SAMPLES, "TrainingMinCleanParityPct": MIN_PARITY_PCT,
                "TrainingEvidenceCounts": dict(sorted(self.training.counts.items())),
                "HoldoutEvidenceCounts": dict(sorted(self.counts.items())),
                "Profiles": [{"Domain":domain, **p} for domain,p in sorted(self.profiles.items())],
                "Totals":metrics(total),
                "ByDomain":[{"Domain":domain, **metrics(m)} for domain,m in sorted(self.groups.items())]}


def replay(train_paths, holdout_paths):
    """Explicit, separate archive lists; preserve originals and emit aggregate data only."""
    train_paths, holdout_paths = list(train_paths), list(holdout_paths)
    if not train_paths or not holdout_paths or len(train_paths)+len(holdout_paths)>MAX_ARCHIVES:
        raise ValueError("require 1+ train and holdout archives, up to 40 total")
    # Same physical path or hardlink cannot occur twice; exact URL overlap is
    # separately excluded. No claim about chronological ordering or URL aliases.
    identities = set()
    for path in train_paths + holdout_paths:
        p = Path(path)
        st = p.stat()
        key = (st.st_dev, st.st_ino)
        if key in identities:
            raise ValueError("duplicate archive identity")
        identities.add(key)
    budget = {"archives":0, "bytes":0}
    training = Training()
    report_status = {"Train":Counter(),"Holdout":Counter()}
    def read(paths, observer, group):
        for path in paths:
            # Stage observations in this invocation: malformed or rejected
            # archives must not affect training/holdout even if a callback fails.
            captured = []
            result = read_archived_report(path, budget,
                trial_observer=lambda urls, receipts: captured.append((tuple(urls), receipts)))
            state = result["Status"] if result["Status"] == "REPORT_AVAILABLE" else result["Reason"]
            report_status[group][state] += 1
            if result["Status"] == "REPORT_AVAILABLE" and len(captured) == 1:
                observer(*captured[0])
    read(train_paths, training.observe, "Train")
    holdout = Holdout(training)
    read(holdout_paths, holdout.observe, "Holdout")
    return {**holdout.result(), "ArchiveStatusCounts": {k:dict(v) for k,v in report_status.items()}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", nargs="+", required=True, help="older Stage2 ZIPs")
    parser.add_argument("--holdout", nargs="+", required=True, help="separate later Stage2 ZIPs")
    args = parser.parse_args(argv)
    print(json.dumps(replay(args.train,args.holdout), ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
