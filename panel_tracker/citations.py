"""Citation verifier: the suite's anti-fabrication guard.

A model-extracted fact is only trusted if its quote can be found in the
document it cites. Facts whose quotes cannot be found are dropped by the
caller and the question is handed to a person instead.
"""

from __future__ import annotations

import re
import unicodedata

from .docs import Document
from .schema import Citation

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—−"), "-")
_QUOTES = {ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"'}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_DASHES).translate(_QUOTES)
    return re.sub(r"\s+", " ", text).strip().lower()


def verify(cit: Citation, docs: dict[str, Document]) -> Citation:
    """Return a copy of ``cit`` with ``verified`` set and the page corrected if needed.

    Rules:
      * the document must exist (by doc_id or file path);
      * the normalized quote must be a substring of the cited page;
      * if it is on a different page of the same document, the page is corrected;
      * an empty or very short quote (< 3 chars) never verifies.
    """
    out = cit.model_copy()
    out.verified = False
    doc = docs.get(cit.doc_id) or next((d for d in docs.values() if d.file == cit.file), None)
    if doc is None:
        return out
    out.doc_id, out.file = doc.doc_id, doc.file
    q = normalize(cit.quote)
    if len(q) < 3:
        return out
    if q in normalize(doc.page_text(cit.page)):
        out.verified = True
        return out
    for i, page in enumerate(doc.pages, start=1):
        if q in normalize(page):
            out.page = i
            out.verified = True
            return out
    return out


def index_docs(docs: list[Document]) -> dict[str, Document]:
    return {d.doc_id: d for d in docs}
