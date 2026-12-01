"""Panel ID normalisation and matching across documents.

Different systems write the same panel differently: "P-04", "P04", "Panel 4",
"PNL-004", "P-4". We reduce each to a key (prefix, number, suffix) and match
on that. Anything that does not match exactly is reported as a candidate for
a person to confirm, never silently accepted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Words that all mean "panel" in a tag prefix.
PANEL_ALIASES = {"P", "PNL", "PANEL", "PB", "PANELBOARD"}

_TAG = re.compile(r"^\s*([A-Za-z]+)?[\s\-_#.]*0*(\d+)\s*[\-_ ]?([A-Za-z]{0,2})\s*$")


@dataclass(frozen=True)
class PanelKey:
    prefix: str
    number: int
    suffix: str

    def __str__(self) -> str:
        return f"{self.prefix}-{self.number:02d}{self.suffix}"


def panel_key(raw: str) -> PanelKey | None:
    """Parse a raw tag into a comparable key. Returns None if it is not tag-shaped."""
    if raw is None:
        return None
    s = re.sub(r"(?i)^\s*panels?\s+(?=[a-z]+[\s\-]?\d)", "", str(raw).strip())  # "Panel P-04" -> "P-04"
    m = _TAG.match(s)
    if not m:
        return None
    prefix = (m.group(1) or "P").upper()
    if prefix in PANEL_ALIASES:
        prefix = "P"
    return PanelKey(prefix, int(m.group(2)), (m.group(3) or "").upper())


_RANGE = re.compile(r"\s*(?:thru|through|to|–|—|\s-\s)\s*", re.I)


def expand_tags(raw: str) -> list[str]:
    """Split "P-01 thru P-03, P-07" into ["P-01", "P-02", "P-03", "P-07"].

    A range expands only when both ends parse with the same prefix and suffix and
    span at most 50 panels; otherwise the text is kept as-is for matching to reject.
    Log shorthand borrows from the tag before it: "LP-2A & 2B" -> LP-2A, LP-02B and
    "LP-2A/B" -> LP-2A, LP-02B.
    """
    out, prev = [], None
    for item in re.split(r"\s*(?:,|;|&|/|\band\b)\s*", str(raw).strip()):
        if not item:
            continue
        if prev and re.fullmatch(r"\d+[A-Za-z]{0,2}", item):  # "2B" after "LP-2A"
            k = panel_key(item)
            out.append(str(PanelKey(prev.prefix, k.number, k.suffix)))
            continue
        if prev and prev.suffix and re.fullmatch(r"[A-Za-z]{1,2}", item):  # "B" after "LP-2A"
            out.append(str(PanelKey(prev.prefix, prev.number, item.upper())))
            continue
        ends = _RANGE.split(item)
        if len(ends) == 2:
            a, b = panel_key(ends[0]), panel_key(ends[1])
            if a and b and a.prefix == b.prefix and a.suffix == b.suffix and 0 <= b.number - a.number <= 50:
                out += [str(PanelKey(a.prefix, n, a.suffix)) for n in range(a.number, b.number + 1)]
                prev = b
                continue
        prev = panel_key(item) if re.match(r"\s*[A-Za-z]", item) else None
        out.append(item)
    return out


def canonical(raw: str) -> str | None:
    k = panel_key(raw)
    return str(k) if k else None


@dataclass
class Match:
    raw: str
    panel_id: str | None
    quality: str  # exact | normalized | none
    candidates: list[str]


def match_to_known(raw: str, known: list[str]) -> Match:
    """Match ``raw`` against the known panel ids from the PO.

    exact       -> string-identical to a known id
    normalized  -> same key after normalisation (e.g. "P04" vs "P-04")
    none        -> no key match; ``candidates`` lists same-number ids for a human to check
    """
    if raw in known:
        return Match(raw, raw, "exact", [raw])
    k = panel_key(raw)
    if k is None:
        return Match(raw, None, "none", [])
    by_key = [kid for kid in known if panel_key(kid) == k]
    if len(by_key) == 1:
        return Match(raw, by_key[0], "normalized", by_key)
    same_number = [kid for kid in known if (pk := panel_key(kid)) and pk.number == k.number]
    return Match(raw, None, "none", by_key or same_number)
