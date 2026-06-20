from pathlib import Path
import tempfile
import unittest

from pypdf import PdfReader, PdfWriter

from pdf_ops import build_initial_page_plan, build_pdf, save_uploaded_pdf


def make_pdf(page_count: int) -> bytes:
    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=200, height=300)
    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as temp:
        path = Path(temp.name)
    try:
        with path.open("wb") as output:
            writer.write(output)
        return path.read_bytes()
    finally:
        path.unlink(missing_ok=True)


class PdfOpsTest(unittest.TestCase):
    def test_build_pdf_can_merge_reorder_and_rotate_pages(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            upload_dir = root / "uploads"
            output_path = root / "edited.pdf"

            first = save_uploaded_pdf(upload_dir, "first.pdf", make_pdf(2))
            second = save_uploaded_pdf(upload_dir, "second.pdf", make_pdf(1))
            pages = build_initial_page_plan([first, second])
            plan = [
                {**pages[2], "rotation": 90},
                pages[0],
            ]

            page_count = build_pdf(upload_dir, plan, output_path)

            self.assertEqual(page_count, 2)
            reader = PdfReader(str(output_path))
            self.assertEqual(len(reader.pages), 2)
            self.assertEqual(reader.pages[0].get("/Rotate"), 90)

    def test_build_pdf_rejects_empty_plan(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(ValueError):
                build_pdf(Path(temp_dir), [], Path(temp_dir) / "empty.pdf")


if __name__ == "__main__":
    unittest.main()
