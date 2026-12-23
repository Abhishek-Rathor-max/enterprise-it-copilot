"""Turn local knowledge-base documents into traceable, bounded text chunks."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

SUPPORTED_EXTENSIONS = frozenset({".md", ".txt", ".pdf", ".docx"})
DEFAULT_MAX_CHARS = 800
DEFAULT_OVERLAP_CHARS = 100
MAX_FILE_BYTES = 10 * 1024 * 1024

_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


@dataclass(frozen=True)
class Section:
    heading: str
    text: str
    page: int | None = None


@dataclass(frozen=True)
class Chunk:
    id: str
    text: str
    metadata: dict[str, str | int]

    @property
    def embedding_text(self) -> str:
        # Include contextual headings when we embed in the next phase.
        return f"title: {self.metadata['section']} | text: {self.text}"


def markdown_sections(text: str, default_heading: str) -> list[Section]:
    """Preserve the hierarchy of ATX Markdown headings and their body text."""
    sections: list[Section] = []
    headings: list[tuple[int, str]] = []
    lines: list[str] = []
    fence: str | None = None

    def flush() -> None:
        body = "\n".join(lines).strip()
        if body:
            heading = " > ".join(title for _, title in headings) or default_heading
            sections.append(Section(heading, body))
        lines.clear()

    for line in text.splitlines():
        marker = _FENCE.match(line)
        if fence is not None:
            lines.append(line)
            if marker and marker.group(1)[0] == fence[0] and len(marker.group(1)) >= len(fence) and not marker.group(2).strip():
                fence = None
            continue
        if marker:
            fence = marker.group(1)
            lines.append(line)
            continue

        heading = _HEADING.match(line)
        if heading:
            flush()
            level = len(heading.group(1))
            title = re.sub(r"\s+#+\s*$", "", heading.group(2)).strip()
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, title))
        else:
            lines.append(line)

    flush()
    return sections


def _pdf_sections(path: Path) -> list[Section]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF support requires pypdf. Install requirements.txt.") from exc

    reader = PdfReader(path)
    if reader.is_encrypted:
        raise ValueError("Encrypted PDFs are not supported.")
    sections = []
    for page_number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            sections.append(Section(f"Page {page_number}", text, page_number))
    return sections


def _docx_sections(path: Path) -> list[Section]:
    try:
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:
        raise RuntimeError("DOCX support requires python-docx. Install requirements.txt.") from exc

    document = Document(path)
    lines = []
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            text = block.text.strip()
            if not text:
                continue
            style = block.style.name if block.style else ""
            match = re.fullmatch(r"Heading ([1-6])", style)
            if match:
                text = "#" * int(match.group(1)) + " " + text
            elif style == "Title":
                text = "# " + text
            lines.append(text)
        elif isinstance(block, Table):
            for row in block.rows:
                lines.append(" | ".join(cell.text.strip() for cell in row.cells))
    return markdown_sections("\n\n".join(lines), path.stem)


def load_sections(path: str | Path) -> list[Section]:
    """Load an approved document format; raise on unsupported or empty text."""
    path = Path(path)
    extension = path.suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported document type: {extension}")
    if not path.is_file():
        raise FileNotFoundError(path)
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"Document exceeds {MAX_FILE_BYTES // (1024 * 1024)} MB.")

    if extension == ".md":
        sections = markdown_sections(path.read_text(encoding="utf-8-sig"), path.stem)
    elif extension == ".txt":
        text = path.read_text(encoding="utf-8-sig").strip()
        sections = [Section(path.stem, text)] if text else []
    elif extension == ".pdf":
        sections = _pdf_sections(path)
    else:
        sections = _docx_sections(path)

    if not sections:
        raise ValueError("No extractable text found. Scanned PDFs may require OCR.")
    return sections


def split_text(
    text: str,
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> list[tuple[str, int, int]]:
    """Split at paragraph, line, sentence or word boundaries when possible.

    Offsets identify exact spans of the section text. Consecutive spans overlap
    by up to overlap_chars. A hard character boundary handles long unbroken text.
    """
    if max_chars < 1 or not 0 <= overlap_chars < max_chars:
        raise ValueError("Require max_chars > 0 and 0 <= overlap_chars < max_chars.")

    spans: list[tuple[str, int, int]] = []
    start = 0
    while start < len(text):
        limit = min(start + max_chars, len(text))
        end = limit
        if limit < len(text):
            # Avoid a boundary so close to the start that overlap stalls progress.
            minimum = start + max(max_chars // 2, overlap_chars + 1)
            for separator in ("\n\n", "\n", ". ", " "):
                pos = text.rfind(separator, minimum, limit)
                if pos >= minimum:
                    end = pos + len(separator)
                    break

        if text[start:end].strip():
            spans.append((text[start:end], start, end))
        if end == len(text):
            break
        start = end - overlap_chars
    return spans


def ingest_document(
    path: str | Path,
    *,
    source: str | None = None,
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> list[Chunk]:
    """Create chunks only. Embedding and indexing are separate stages.

    The caller may specify a stable logical source identifier to distinguish
    documents sharing a filename. No absolute local path enters metadata.
    """
    path = Path(path)
    source = source or path.name
    sections = load_sections(path)
    doc_id = hashlib.sha256(source.encode("utf-8")).hexdigest()
    chunks: list[Chunk] = []
    for section_index, section in enumerate(sections):
        for text, start, end in split_text(section.text, max_chars, overlap_chars):
            chunk_index = len(chunks)
            metadata: dict[str, str | int] = {
                "source": source,
                "document_id": doc_id,
                "section": section.heading,
                "section_index": section_index,
                "chunk_index": chunk_index,
                "start_char": start,
                "end_char": end,
                "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            }
            if section.page is not None:
                metadata["page"] = section.page
            chunks.append(Chunk(f"{doc_id}:{chunk_index}", text, metadata))
    return chunks


def ingest_directory(directory: str | Path) -> list[Chunk]:
    """Load supported documents in deterministic filename order."""
    directory = Path(directory)
    chunks: list[Chunk] = []
    for path in sorted(directory.iterdir()):
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
            chunks.extend(ingest_document(path))
    return chunks
