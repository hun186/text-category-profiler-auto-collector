"""Bounded, offline extraction of explicitly public Schema.org articleBody."""
import json
import re
from urllib.parse import urljoin, urlsplit, urldefrag

from bs4 import BeautifulSoup

MAX_SCRIPT_CHARS = 1_000_000
MAX_TOTAL_CHARS = 2_000_000
MAX_SCRIPTS = 32
MAX_NODES = 256
MAX_DEPTH = 12
ARTICLE_TYPES = frozenset({
    "Article", "NewsArticle", "Report", "TechArticle", "ScholarlyArticle",
    "AnalysisNewsArticle", "ReportageNewsArticle", "OpinionNewsArticle",
    "BlogPosting", "MedicalScholarlyArticle",
})
RESTRICTED_TEXT = re.compile(
    r"access denied|captcha|verify you are human|checking your browser|"
    r"subscription required|sign in to continue|this content is for subscribers|"
    r"you have reached your article limit|subscribe to (?:continue|read)|"
    r"登入後才能閱讀|登入後繼續閱讀|訂閱後繼續閱讀|僅限訂閱會員|"
    r"付費會員限定|請先登入以繼續|請驗證您不是機器人", re.I)


def _article_type(node):
    types = node.get("@type", [])
    if isinstance(types, str):
        types = [types]
    return isinstance(types, list) and any(
        isinstance(t, str) and (
            t in ARTICLE_TYPES or any(
                t == prefix + name for prefix in ("https://schema.org/", "http://schema.org/")
                for name in ARTICLE_TYPES))
        for t in types)


def _free(value):
    if value is True or (isinstance(value, str) and value.casefold() == "true"):
        return True
    if value is False or (isinstance(value, str) and value.casefold() == "false"):
        return False
    return None


def _same_page(node, page_url, canonicalize):
    target = canonicalize(page_url)
    if not target:
        return False
    values = [node.get("url")]
    main = node.get("mainEntityOfPage")
    if isinstance(main, dict):
        values += [main.get("@id"), main.get("url")]
    else:
        values.append(main)
    # Do not accept fragment-only IDs or an unrelated Article on the same page.
    for value in values:
        if not isinstance(value, str) or not value.strip() or value.startswith("#"):
            continue
        try:
            resolved, _ = urldefrag(urljoin(page_url, value.strip()))
            if canonicalize(resolved) == target:
                return True
        except ValueError:
            continue
    return False


def _nodes(root):
    stack = [(root, 0)]
    count = 0
    while stack:
        node, depth = stack.pop()
        count += 1
        if count > MAX_NODES or depth > MAX_DEPTH:
            raise ValueError("JSON-LD traversal budget exceeded")
        if isinstance(node, list):
            if len(node) > MAX_NODES:
                raise ValueError("JSON-LD list budget exceeded")
            stack.extend((child, depth + 1) for child in reversed(node))
        elif isinstance(node, dict):
            yield node
            for key in ("@graph", "mainEntity"):
                child = node.get(key)
                if isinstance(child, (dict, list)):
                    stack.append((child, depth + 1))


def _has_restricted_part(node):
    if "hasPart" not in node:
        return False
    # Conservative: only accept inline, explicitly public parts; do not resolve references.
    stack = [(node["hasPart"], 0)]
    count = 0
    while stack:
        part, depth = stack.pop()
        count += 1
        if count > MAX_NODES or depth > MAX_DEPTH:
            return True
        if isinstance(part, list):
            if not part or len(part) > MAX_NODES:
                return True
            stack.extend((item, depth + 1) for item in part)
        elif isinstance(part, dict):
            if _free(part.get("isAccessibleForFree")) is not True:
                return True
            if "hasPart" in part:
                stack.append((part["hasPart"], depth + 1))
        else:
            return True
    return False


def extract_public_article_body(html, page_url, canonicalize):
    """Return a single matching, explicitly free candidate or empty string.

    No network, JS execution, external context resolution, or access bypass.
    Missing/ambiguous access declarations are intentionally not accepted.
    """
    soup = BeautifulSoup(html, "lxml")
    visible = soup.get_text(" ", strip=True)
    if RESTRICTED_TEXT.search(visible):
        return ""
    scripts = soup.find_all("script", attrs={"type": re.compile(
        r"^application/ld\+json(?:\s*;.*)?$", re.I)}, limit=MAX_SCRIPTS + 1)
    if len(scripts) > MAX_SCRIPTS:
        return ""
    candidates = set()
    total = 0
    for script in scripts:
        raw = script.string
        if not isinstance(raw, str):
            continue
        total += len(raw)
        if len(raw) > MAX_SCRIPT_CHARS or total > MAX_TOTAL_CHARS:
            return ""
        try:
            parsed = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        try:
            for node in _nodes(parsed):
                if not _article_type(node) or not _same_page(node, page_url, canonicalize):
                    continue
                if _free(node.get("isAccessibleForFree")) is not True or _has_restricted_part(node):
                    return ""
                body = node.get("articleBody")
                if not isinstance(body, str) or not body.strip():
                    continue
                if "\x00" in body or RESTRICTED_TEXT.search(body):
                    return ""
                # Only plain text; do not parse embedded markup or hidden HTML.
                if re.search(r"</?[A-Za-z][^>]*>", body):
                    continue
                candidates.add(body.strip())
                if len(candidates) > 1:
                    return ""
        except (ValueError, RecursionError):
            return ""
    return next(iter(candidates), "")
