"""Canonical, self-reported AI service names; not identity attestation."""
from __future__ import annotations

import re

from taxonomy_review.class_table_metadata import MetadataError

STANDARD_SERVICES = (
    "ChatGPT", "Codex", "Claude", "Claude Code", "Gemini", "Gemini CLI",
    "Microsoft Copilot", "GitHub Copilot", "Grok", "DeepSeek", "Perplexity",
    "Qwen", "Doubao", "Unknown AI",
)
_CANONICAL = {name.casefold(): name for name in STANDARD_SERVICES}
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .+_-]{0,78}[A-Za-z0-9+]|[A-Za-z0-9]")


def validate_service(value: str) -> str:
    """Accept listed canonical spelling or a bounded, stable English name."""
    if (not isinstance(value, str) or not _NAME.fullmatch(value)
            or value.casefold() == "unrecorded"
            or "  " in value
            or _CANONICAL.get(value.casefold(), value) != value):
        raise MetadataError("invalid or noncanonical AI service name")
    return value


def edge_service(note: str) -> str | None:
    """Read a terminal fullwidth attribution; unmarked historical rows are valid."""
    if "；＠" not in note:
        return None
    _, _, value = note.rpartition("；＠")
    return validate_service(value)
