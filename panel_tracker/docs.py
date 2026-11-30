"""Load project documents into page-addressable text.

Every specialist reads documents through this module, so citations always
refer to the same page numbering and the verifier checks against the same
text the model saw.
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
TEXT_SUFFIXES = {".txt", ".md", ".eml"}
SUPPORTED = {".pdf", ".csv", ".xlsx"} | TEXT_SUFFIXES | IMAGE_SUFFIXES


@dataclass
class Document:
    doc_id: str
    file: str  # relative to project dir
    path: Path
    kind: str  # pdf | table | text | image
    pages: list[str] = field(default_factory=list)  # page/sheet text, 1-based by index+1
    rows: list[dict] = field(default_factory=list)  # for tables: one dict per data row
    transcribed: bool = False  # image text produced by a model transcription, not a text layer

    def page_text(self, page: int | None) -> str:
        if page is None:
            return "\n".join(self.pages)
        if 1 <= page <= len(self.pages):
            return self.pages[page - 1]
        return ""

    def as_prompt_text(self) -> str:
        """Text with explicit page markers, so the model can cite pages."""
        parts = []
        for i, txt in enumerate(self.pages, start=1):
            parts.append(f"=== {self.file} | page {i} ===\n{txt}")
        return "\n\n".join(parts)


def _load_pdf(path: Path) -> list[str]:
    import pdfplumber

    pages: list[str] = []
    with pdfplumber.open(path) as pdf:
        for p in pdf.pages:
            pages.append(p.extract_text() or "")
    return pages


def _rows_to_text(header: list[str], rows: list[list[str]]) -> str:
    lines = [" | ".join(header)]
    for i, r in enumerate(rows, start=2):  # row 1 is the header, like a spreadsheet
        lines.append(f"[row {i}] " + " | ".join(str(c) for c in r))
    return "\n".join(lines)


def _load_csv(path: Path) -> tuple[list[str], list[dict]]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = list(csv.reader(f))
    if not reader:
        return [""], []
    header, body = reader[0], reader[1:]
    dict_rows = [dict(zip(header, r)) | {"_row": i} for i, r in enumerate(body, start=2)]
    return [_rows_to_text(header, body)], dict_rows


def _load_xlsx(path: Path) -> tuple[list[str], list[dict]]:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    pages, dict_rows = [], []
    for ws in wb.worksheets:
        values = [["" if c is None else str(c) for c in row] for row in ws.iter_rows(values_only=True)]
        if not values:
            pages.append("")
            continue
        header, body = values[0], values[1:]
        pages.append(f"[sheet {ws.title}]\n" + _rows_to_text(header, body))
        dict_rows += [dict(zip(header, r)) | {"_row": i, "_sheet": ws.title} for i, r in enumerate(body, start=2)]
    return pages, dict_rows


def load_document(path: Path, root: Path) -> Document:
    suffix = path.suffix.lower()
    rel = str(path.relative_to(root))
    doc = Document(doc_id=path.stem, file=rel, path=path, kind="text")
    if suffix == ".pdf":
        doc.kind, doc.pages = "pdf", _load_pdf(path)
    elif suffix == ".csv":
        doc.kind = "table"
        doc.pages, doc.rows = _load_csv(path)
    elif suffix == ".xlsx":
        doc.kind = "table"
        doc.pages, doc.rows = _load_xlsx(path)
    elif suffix in TEXT_SUFFIXES:
        doc.pages = [path.read_text(encoding="utf-8")]
    elif suffix in IMAGE_SUFFIXES:
        doc.kind = "image"  # pages filled later by llm.transcribe_image
    else:
        raise ValueError(f"Unsupported file type: {path}")
    return doc


def load_project(project_dir: str | Path) -> list[Document]:
    root = Path(project_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Project directory not found: {root}")
    files = sorted(
        p for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED and "labels" not in p.parts and p.name != "labels.json"
    )
    return [load_document(p, root) for p in files]


def digest(docs: list[Document]) -> str:
    h = hashlib.sha256()
    for d in sorted(docs, key=lambda d: d.file):
        h.update(d.file.encode())
        h.update(d.path.read_bytes())
    return h.hexdigest()
