"""Language policy: never claim certainty. Use candidate / edge / EV."""

from __future__ import annotations

import re
from typing import Any

FORBIDDEN = ("guaranteed", "certain", "100%")
ALLOWED_FRAMING = ("candidate", "edge", "EV")

_FORBIDDEN_RE = re.compile(
    r"\bguaranteed\b|\bcertain\b|100\s*%",
    re.IGNORECASE,
)


def contains_forbidden_language(text: Any) -> bool:
    """True when a log/UI string uses forbidden certainty language."""

    return bool(_FORBIDDEN_RE.search(str(text or "")))


def sanitize_text(text: Any) -> str:
    """Replace forbidden certainty language with candidate/edge framing."""

    raw = str(text or "")
    cleaned = re.sub(r"\bguaranteed\b", "candidate", raw, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bcertain\b", "edge", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"100\s*%", "EV", cleaned, flags=re.IGNORECASE)
    return cleaned
