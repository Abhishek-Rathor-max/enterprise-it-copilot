import tempfile
import unittest
from pathlib import Path

from app.services.ingestion import (
    ingest_directory,
    ingest_document,
    load_sections,
    markdown_sections,
    split_text,
)

SAMPLE_KB = Path(__file__).resolve().parents[1] / "data" / "sample_kb"


class IngestionTests(unittest.TestCase):
    def test_sample_documents_preserve_eight_sections(self):
        chunks = ingest_directory(SAMPLE_KB)
        self.assertEqual(len(chunks), 8)
        self.assertEqual(len({chunk.id for chunk in chunks}), 8)
        self.assertEqual({chunk.metadata["source"] for chunk in chunks}, {
            "company_it_handbook.md", "service_desk_runbook.md"
        })
        vpn = next(c for c in chunks if c.metadata["section"].endswith("VPN Access"))
        self.assertIn("NovaSecure VPN client", vpn.text)
        self.assertIn("VPN Access", vpn.embedding_text)
        self.assertTrue(all(len(c.text) <= 800 for c in chunks))

    def test_chunk_ids_are_stable_and_distinct_by_source(self):
        path = SAMPLE_KB / "company_it_handbook.md"
        first = ingest_document(path)
        self.assertEqual(first, ingest_document(path))
        self.assertNotEqual(first[0].id, ingest_document(path, source="other/handbook.md")[0].id)

    def test_split_spans_preserve_all_text_and_overlap(self):
        text = "First paragraph. " * 30 + "\n\n" + "Second paragraph. " * 30
        spans = split_text(text, max_chars=80, overlap_chars=12)
        self.assertGreater(len(spans), 1)
        self.assertEqual(spans[0][1], 0)
        self.assertEqual(spans[-1][2], len(text))
        for chunk, start, end in spans:
            self.assertEqual(chunk, text[start:end])
            self.assertLessEqual(len(chunk), 80)
        for prev, curr in zip(spans, spans[1:]):
            self.assertEqual(prev[2] - curr[1], 12)
            self.assertGreater(curr[1], prev[1])

    def test_unbroken_long_text(self):
        text = "x" * 320
        spans = split_text(text, max_chars=40, overlap_chars=10)
        self.assertEqual(spans[-1][2], len(text))
        self.assertTrue(all(len(c[0]) <= 40 for c in spans))

    def test_invalid_chunk_parameters(self):
        for size, overlap in [(0, 0), (100, 100), (100, -1)]:
            with self.subTest(size=size, overlap=overlap):
                with self.assertRaises(ValueError):
                    split_text("some text", size, overlap)

    def test_markdown_heading_inside_code_is_not_a_section(self):
        text = "# Guide\n## Setup\n```python\n# Comment\n```\n## Next\nInstructions"
        sections = markdown_sections(text, "File")
        self.assertEqual([s.heading for s in sections], ["Guide > Setup", "Guide > Next"])
        self.assertIn("# Comment", sections[0].text)

    def test_plain_text_and_empty_or_unsupported_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "guide.txt"
            path.write_text("Reset your password through the portal.", encoding="utf-8")
            chunks = ingest_document(path)
            self.assertEqual(chunks[0].text, "Reset your password through the portal.")
            self.assertEqual(chunks[0].metadata["source"], "guide.txt")
            path.write_text("   ", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "No extractable text"):
                load_sections(path)
            unsupported = root / "file.exe"
            unsupported.write_bytes(b"abc")
            with self.assertRaisesRegex(ValueError, "Unsupported"):
                load_sections(unsupported)

    def check_public_parser(self, path):
        from app.services.upload import upload_document
        from unittest.mock import patch, Mock
        db = Mock()
        db.scroll.return_value = ([], None)
        with (path.open("rb") as file,
              patch("app.services.upload.prepare_records", return_value=[]) as prepare,
              patch("app.services.upload.save_verified", return_value=1)):
            upload_document(db, "test", Mock(), path.name, file, temporary=True)
            self.assertTrue(prepare.call_args.args[0][0].text)

    def test_docx_headings_and_tables(self):
        from docx import Document

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "guide.docx"
            document = Document()
            document.add_heading("VPN Setup", level=1)
            document.add_paragraph("Install the approved client.")
            table = document.add_table(rows=1, cols=2)
            table.cell(0, 0).text = "Status"
            table.cell(0, 1).text = "Ready"
            document.save(path)
            self.check_public_parser(path)
            sections = load_sections(path)
            self.assertEqual(sections[0].heading, "VPN Setup")
            self.assertIn("Status | Ready", sections[0].text)

    def test_pdf_text_and_page_metadata(self):
        from pypdf import PdfWriter
        from pypdf.generic import (
            DecodedStreamObject, DictionaryObject, NameObject,
        )

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "guide.pdf"
            writer = PdfWriter()
            page = writer.add_blank_page(width=400, height=400)
            font = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
            })
            stream = DecodedStreamObject()
            stream.set_data(b"BT /F1 12 Tf 20 300 Td (VPN setup instructions) Tj ET")
            page[NameObject("/Contents")] = writer._add_object(stream)
            with path.open("wb") as output:
                writer.write(output)
            self.check_public_parser(path)
            chunks = ingest_document(path)
            self.assertEqual(chunks[0].metadata["page"], 1)
            self.assertIn("VPN setup instructions", chunks[0].text)


if __name__ == "__main__":
    unittest.main()
