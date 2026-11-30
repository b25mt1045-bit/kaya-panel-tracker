"""Confidence scoring and the human-handoff policy, shared by all agents."""

from __future__ import annotations

from .schema import Citation

FINAL = 0.85  # at or above: answer stands on its own
REVIEW = 0.60  # between REVIEW and FINAL: answer given, but a person should confirm
# below REVIEW: status becomes UNCERTAIN and the question goes to a person

MATCH_QUALITY = {"exact": 1.0, "normalized": 0.95, "serial": 0.9, "none": 0.3}


def combine(*parts: float) -> float:
    """Confidence of a conclusion that needs all parts to be right (product, clamped)."""
    c = 1.0
    for p in parts:
        c *= max(0.0, min(1.0, p))
    return round(c, 3)


def evidence_confidence(citations: list[Citation], extraction_conf: float = 0.95) -> float:
    """Every citation must be verified; any unverified one caps confidence low."""
    if not citations:
        return 0.0
    if not all(c.verified for c in citations):
        return min(extraction_conf, 0.4)
    return extraction_conf


def handoff(confidence: float) -> tuple[bool, bool]:
    """Return (needs_human, uncertain)."""
    if confidence >= FINAL:
        return False, False
    if confidence >= REVIEW:
        return True, False
    return True, True
