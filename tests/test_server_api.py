from __future__ import annotations

from http.server import ThreadingHTTPServer
from pathlib import Path
import json
import tempfile
import threading
import unittest
import urllib.request

from pypdf import PdfReader, PdfWriter

import server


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


def multipart_body(
    files: list[tuple[str, bytes]], fields: dict[str, str] | None = None
) -> tuple[bytes, str]:
    boundary = "----PdfEditorTestBoundary"
    chunks: list[bytes] = []
    for name, value in (fields or {}).items():
        chunks.extend(
            [
                f"--{boundary}\r\n".encode(),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
                value.encode("utf-8"),
                b"\r\n",
            ]
        )
    for filename, content in files:
        chunks.extend(
            [
                f"--{boundary}\r\n".encode(),
                (
                    'Content-Disposition: form-data; name="files"; '
                    f'filename="{filename}"\r\n'
                ).encode(),
                b"Content-Type: application/pdf\r\n\r\n",
                content,
                b"\r\n",
            ]
        )
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


class ServerApiTest(unittest.TestCase):
    def test_upload_export_and_download(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            server.WORK_DIR = root / "work"
            server.UPLOAD_ROOT = server.WORK_DIR / "uploads"
            server.OUTPUT_ROOT = server.WORK_DIR / "outputs"
            server.THUMB_ROOT = server.WORK_DIR / "thumbs"
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.PdfEditorHandler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()

            try:
                base_url = f"http://127.0.0.1:{httpd.server_port}"
                body, content_type = multipart_body(
                    [
                        ("a.pdf", make_pdf(2)),
                        ("b.pdf", make_pdf(1)),
                    ]
                )
                upload = urllib.request.Request(
                    f"{base_url}/api/upload",
                    data=body,
                    headers={"Content-Type": content_type},
                    method="POST",
                )
                with urllib.request.urlopen(upload, timeout=5) as response:
                    payload = json.loads(response.read().decode("utf-8"))

                self.assertEqual(len(payload["files"]), 2)
                self.assertEqual(len(payload["pages"]), 3)
                self.assertIn("thumbnailUrl", payload["pages"][0])

                try:
                    server.find_pdftoppm()
                except ValueError as exc:
                    self.skipTest(str(exc))
                with urllib.request.urlopen(
                    f"{base_url}{payload['pages'][0]['thumbnailUrl']}", timeout=5
                ) as response:
                    thumbnail = response.read()
                self.assertTrue(thumbnail.startswith(b"\x89PNG\r\n\x1a\n"))

                export_plan = [
                    {**payload["pages"][2], "rotation": 90},
                    payload["pages"][0],
                ]
                export = urllib.request.Request(
                    f"{base_url}/api/export",
                    data=json.dumps(
                        {
                            "sessionId": payload["sessionId"],
                            "pages": export_plan,
                            "outputName": "custom report",
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(export, timeout=5) as response:
                    exported = json.loads(response.read().decode("utf-8"))

                with urllib.request.urlopen(
                    f"{base_url}{exported['downloadUrl']}", timeout=5
                ) as response:
                    edited_pdf = response.read()
                    disposition = response.headers.get("Content-Disposition")

                output_path = root / "edited.pdf"
                output_path.write_bytes(edited_pdf)
                reader = PdfReader(str(output_path))
                self.assertEqual(len(reader.pages), 2)
                self.assertEqual(reader.pages[0].get("/Rotate"), 90)
                self.assertIn('filename="custom report.pdf"', disposition)
            finally:
                httpd.shutdown()
                thread.join(timeout=5)
                httpd.server_close()

    def test_upload_can_append_to_existing_session(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            server.WORK_DIR = root / "work"
            server.UPLOAD_ROOT = server.WORK_DIR / "uploads"
            server.OUTPUT_ROOT = server.WORK_DIR / "outputs"
            server.THUMB_ROOT = server.WORK_DIR / "thumbs"
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.PdfEditorHandler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()

            try:
                base_url = f"http://127.0.0.1:{httpd.server_port}"
                body, content_type = multipart_body([("first.pdf", make_pdf(1))])
                upload = urllib.request.Request(
                    f"{base_url}/api/upload",
                    data=body,
                    headers={"Content-Type": content_type},
                    method="POST",
                )
                with urllib.request.urlopen(upload, timeout=5) as response:
                    first_payload = json.loads(response.read().decode("utf-8"))

                body, content_type = multipart_body(
                    [("second.pdf", make_pdf(2))],
                    fields={"sessionId": first_payload["sessionId"]},
                )
                append_upload = urllib.request.Request(
                    f"{base_url}/api/upload",
                    data=body,
                    headers={"Content-Type": content_type},
                    method="POST",
                )
                with urllib.request.urlopen(append_upload, timeout=5) as response:
                    second_payload = json.loads(response.read().decode("utf-8"))

                self.assertEqual(second_payload["sessionId"], first_payload["sessionId"])
                self.assertEqual(len(second_payload["files"]), 1)
                self.assertEqual(len(second_payload["pages"]), 2)
            finally:
                httpd.shutdown()
                thread.join(timeout=5)
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()
