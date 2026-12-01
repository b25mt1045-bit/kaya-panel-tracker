"""The source behind a citation, for the dashboard's source viewer.

Given a project, a file, a page and a quote, returns what a person would see:
the rendered page (PDF), the photo or scan itself (images, image-only PDFs), or
the rows / lines of a spreadsheet, CSV or email. On a PDF with a text layer the
quote is located on the page and returned as highlight boxes (fractions of the
page size), so the viewer can draw them over the image.
"""

from __future__ import annotations

import base64
import io
import re
from pathlib import Path

from .citations import normalize
from .docs import IMAGE_SUFFIXES, load_document

DPI = 110
MAX_IMAGE_PX = 1400
_DASH = "-‐‑‒–—−"


def _data_url(img, fmt: str = "JPEG") -> str:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, fmt, quality=82)
    return f"data:image/{fmt.lower()};base64," + base64.b64encode(buf.getvalue()).decode()


def _pattern(quote: str) -> str:
    """The quote as a regex that tolerates any whitespace and dash style between and inside words."""
    words = quote.split()
    esc = lambda w: "".join(f"[{re.escape(_DASH)}]" if ch in _DASH else re.escape(ch) for ch in w)
    return r"\s*".join(esc(w) for w in words)  # \s* also survives cells that extraction glues together


def _pdf_page(path: Path, page: int, quote: str) -> dict:
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        n = len(pdf.pages)
        page = min(max(page or 1, 1), n)
        pg = pdf.pages[page - 1]
        text = pg.extract_text() or ""
        boxes = []
        if quote and len(text.strip()) >= 20:
            for m in pg.search(_pattern(quote), regex=True, case=False, return_chars=True):
                lines: dict[int, list] = {}
                for c in m["chars"]:
                    lines.setdefault(round(c["top"] / 3), []).append(c)
                for cs in lines.values():
                    x0, x1 = max(min(c["x0"] for c in cs), 0), min(max(c["x1"] for c in cs), pg.width)  # text can run off the page
                    top, bottom = min(c["top"] for c in cs), max(c["bottom"] for c in cs)
                    boxes.append({"x": x0 / pg.width, "y": top / pg.height,
                                  "w": (x1 - x0) / pg.width, "h": (bottom - top) / pg.height})
                break  # the first occurrence is the one the verifier matched
        img = pg.to_image(resolution=DPI).original
        scanned = len(text.strip()) < 20
    return {"kind": "image", "image": _data_url(img), "page": page, "pages": n, "boxes": boxes,
            "scanned": scanned, "found": bool(boxes)}


def _photo(path: Path) -> dict:
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(Image.open(path))
    img.thumbnail((MAX_IMAGE_PX, MAX_IMAGE_PX))
    return {"kind": "image", "image": _data_url(img), "page": 1, "pages": 1, "boxes": [], "scanned": True, "found": False}


def _text(doc, page: int, quote: str) -> dict:
    """Spreadsheets, CSVs and emails: the lines of the page, with the quoted line(s) marked."""
    page = min(max(page or 1, 1), max(len(doc.pages), 1))
    lines = (doc.page_text(page) or "").splitlines()
    q = normalize(quote)
    hit = [i for i, ln in enumerate(lines) if q and (q in normalize(ln) or normalize(ln) in q and len(ln.strip()) > 3)]
    if not hit and q:  # quote spans several lines (e.g. an email paragraph): mark the lines it covers
        joined = normalize("\n".join(lines))
        at = joined.find(q)
        if at >= 0:
            pos = 0
            for i, ln in enumerate(lines):
                end = pos + len(normalize(ln)) + 1
                if pos <= at + len(q) and end > at:
                    hit.append(i)
                pos = end
    return {"kind": "text", "lines": lines[:400], "hits": hit, "page": page, "pages": len(doc.pages), "found": bool(hit)}


def source_view(project_dir: str | Path, file: str, page: int | None, quote: str) -> dict:
    root = Path(project_dir).resolve()
    path = (root / file).resolve()
    if root not in path.parents or not path.is_file():  # never read outside the project folder
        raise ValueError(f"{file!r} is not a document in this project.")
    out = {"file": file, "quote": quote}
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return out | _pdf_page(path, page or 1, quote)
    if suffix in IMAGE_SUFFIXES:
        return out | _photo(path)
    return out | _text(load_document(path, root), page or 1, quote)
