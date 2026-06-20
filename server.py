from __future__ import annotations

import argparse
import json
import mimetypes
import os
import shutil
import subprocess
from email.parser import BytesParser
from email.policy import default
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse
from uuid import uuid4

from pdf_ops import build_initial_page_plan, build_pdf, save_uploaded_pdf


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
WORK_DIR = ROOT / "work"
UPLOAD_ROOT = WORK_DIR / "uploads"
OUTPUT_ROOT = WORK_DIR / "outputs"
THUMB_ROOT = WORK_DIR / "thumbs"
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
BUNDLED_BIN_DIR = Path.home() / ".cache" / "codex-runtimes" / "codex-primary-runtime" / "dependencies" / "bin"


class PdfEditorHandler(BaseHTTPRequestHandler):
    server_version = "PdfEditor/1.0"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self.serve_static("index.html")
            return
        if parsed.path.startswith("/static/"):
            self.serve_static(parsed.path.removeprefix("/static/"))
            return
        if parsed.path == "/download":
            self.handle_download(parse_qs(parsed.query))
            return
        if parsed.path == "/thumb":
            self.handle_thumbnail(parse_qs(parsed.query))
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/upload":
            self.handle_upload()
            return
        if parsed.path == "/api/export":
            self.handle_export()
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def serve_static(self, relative_path: str) -> None:
        target = (STATIC_DIR / relative_path).resolve()
        if STATIC_DIR.resolve() not in target.parents and target != STATIC_DIR.resolve():
            self.send_error(HTTPStatus.FORBIDDEN, "Forbidden")
            return
        if not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return

        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {
            "application/javascript",
            "application/json",
        }:
            content_type = f"{content_type}; charset=utf-8"
        content = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def handle_upload(self) -> None:
        content_length = int(self.headers.get("Content-Length", "0"))
        if content_length <= 0:
            self.send_json({"error": "No files were sent."}, HTTPStatus.BAD_REQUEST)
            return
        if content_length > MAX_UPLOAD_BYTES:
            self.send_json({"error": "Upload is too large."}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return

        try:
            fields, files = self.read_multipart_form(content_length)
            requested_session_id = clean_token(fields.get("sessionId", ""))
            if requested_session_id and (UPLOAD_ROOT / requested_session_id).is_dir():
                session_id = requested_session_id
            else:
                session_id = uuid4().hex
            upload_dir = UPLOAD_ROOT / session_id

            uploaded = []
            for filename, content in files:
                if not filename:
                    continue
                uploaded.append(save_uploaded_pdf(upload_dir, filename, content))

            if not uploaded:
                self.send_json({"error": "Please choose at least one PDF."}, HTTPStatus.BAD_REQUEST)
                return

            pages = build_initial_page_plan(uploaded)
            add_thumbnail_urls(session_id, pages)
            self.send_json(
                {
                    "sessionId": session_id,
                    "files": [
                        {
                            "fileId": item.file_id,
                            "fileName": item.filename,
                            "pageCount": item.page_count,
                        }
                        for item in uploaded
                    ],
                    "pages": pages,
                }
            )
        except ValueError as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception:
            self.send_json({"error": "Upload failed."}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def handle_export(self) -> None:
        try:
            payload = self.read_json_body()
            session_id = clean_token(payload.get("sessionId", ""))
            pages = payload.get("pages", [])
            output_name = safe_download_name(payload.get("outputName", "edited.pdf"))
            if not session_id or not isinstance(pages, list):
                raise ValueError("Invalid export request.")

            upload_dir = UPLOAD_ROOT / session_id
            if not upload_dir.is_dir():
                raise ValueError("The editing session has expired. Please upload the files again.")

            output_id = uuid4().hex
            output_path = OUTPUT_ROOT / f"{output_id}.pdf"
            page_count = build_pdf(upload_dir, pages, output_path)
            self.send_json(
                {
                    "downloadUrl": f"/download?id={output_id}&name={quote(output_name)}",
                    "pageCount": page_count,
                }
            )
        except ValueError as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception:
            self.send_json({"error": "Export failed."}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def handle_download(self, query: dict[str, list[str]]) -> None:
        output_id = clean_token(query.get("id", [""])[0])
        output_name = safe_download_name(query.get("name", ["edited.pdf"])[0])
        output_path = OUTPUT_ROOT / f"{output_id}.pdf"
        if not output_id or not output_path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return

        content = output_path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/pdf")
        ascii_name = safe_ascii_download_name(output_name)
        encoded_name = quote(output_name.encode("utf-8"))
        self.send_header(
            "Content-Disposition",
            f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded_name}",
        )
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def handle_thumbnail(self, query: dict[str, list[str]]) -> None:
        try:
            session_id = clean_token(query.get("session", [""])[0])
            file_id = clean_token(query.get("file", [""])[0])
            page_number = int(query.get("page", ["0"])[0])
            if not session_id or not file_id or page_number < 1:
                raise ValueError("Invalid thumbnail request.")

            upload_dir = UPLOAD_ROOT / session_id
            source_path = find_source_pdf(upload_dir, file_id)
            thumbnail_path = render_thumbnail(session_id, file_id, page_number, source_path)
        except ValueError as exc:
            self.send_error(HTTPStatus.BAD_REQUEST, str(exc))
            return
        except Exception:
            self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Thumbnail failed")
            return

        content = thumbnail_path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "image/png")
        self.send_header("Cache-Control", "public, max-age=86400")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def read_json_body(self) -> dict:
        content_length = int(self.headers.get("Content-Length", "0"))
        if content_length <= 0:
            raise ValueError("Request body is empty.")
        if content_length > MAX_UPLOAD_BYTES:
            raise ValueError("Request body is too large.")
        raw_body = self.rfile.read(content_length)
        return json.loads(raw_body.decode("utf-8"))

    def read_multipart_form(self, content_length: int) -> tuple[dict[str, str], list[tuple[str, bytes]]]:
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            raise ValueError("Expected multipart form data.")

        body = self.rfile.read(content_length)
        message = BytesParser(policy=default).parsebytes(
            b"Content-Type: "
            + content_type.encode("utf-8")
            + b"\r\nMIME-Version: 1.0\r\n\r\n"
            + body
        )
        fields: dict[str, str] = {}
        files: list[tuple[str, bytes]] = []
        for part in message.iter_parts():
            name = part.get_param("name", header="content-disposition")
            if not name:
                continue
            if part.get_filename():
                payload = part.get_payload(decode=True) or b""
                files.append((part.get_filename() or "", payload))
            else:
                fields[name] = part.get_content()
        return fields, files

    def send_json(self, payload: dict, status: HTTPStatus = HTTPStatus.OK) -> None:
        content = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.address_string()} - {format % args}")


def clean_token(value: str) -> str:
    return "".join(ch for ch in str(value) if ch.isalnum())


def safe_download_name(value: object) -> str:
    name = "".join(
        ch for ch in str(value or "edited.pdf")
        if ch.isalnum() or ch in (" ", ".", "_", "-")
    ).strip(" .")
    if not name:
        name = "edited.pdf"
    if not name.lower().endswith(".pdf"):
        name = f"{name}.pdf"
    return name


def safe_ascii_download_name(value: object) -> str:
    name = "".join(
        ch for ch in str(value or "edited.pdf")
        if ch.isascii() and (ch.isalnum() or ch in (" ", ".", "_", "-"))
    ).strip(" .")
    if not name:
        name = "edited.pdf"
    if not name.lower().endswith(".pdf"):
        name = f"{name}.pdf"
    return name


def add_thumbnail_urls(session_id: str, pages: list[dict]) -> None:
    for page in pages:
        page["thumbnailUrl"] = (
            f"/thumb?session={session_id}&file={page['fileId']}&page={page['pageNumber']}"
        )


def find_source_pdf(upload_dir: Path, file_id: str) -> Path:
    matches = [
        path for path in upload_dir.iterdir()
        if path.is_file() and path.name.startswith(f"{file_id}_")
    ] if upload_dir.is_dir() else []
    if not matches:
        raise ValueError("Source PDF not found.")
    return matches[0]


def render_thumbnail(session_id: str, file_id: str, page_number: int, source_path: Path) -> Path:
    output_dir = THUMB_ROOT / session_id / file_id
    output_dir.mkdir(parents=True, exist_ok=True)
    output_prefix = output_dir / f"page_{page_number}"
    output_path = output_prefix.with_suffix(".png")
    if output_path.is_file():
        return output_path

    pdftoppm = find_pdftoppm()
    subprocess.run(
        [
            str(pdftoppm),
            "-png",
            "-singlefile",
            "-f",
            str(page_number),
            "-l",
            str(page_number),
            "-scale-to",
            "420",
            str(source_path),
            str(output_prefix),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if not output_path.is_file():
        raise ValueError("Thumbnail was not created.")
    return output_path


def find_pdftoppm() -> Path:
    candidates = [
        BUNDLED_BIN_DIR / ("pdftoppm.exe" if is_windows() else "pdftoppm"),
        BUNDLED_BIN_DIR.parent / "native" / "poppler" / "Library" / "bin" / "pdftoppm.exe",
        BUNDLED_BIN_DIR / "pdftoppm.cmd",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    found = shutil.which("pdftoppm")
    if found:
        return Path(found)
    raise ValueError("pdftoppm is required to render page images.")


def is_windows() -> bool:
    return os.name == "nt"


def main() -> None:
    parser = argparse.ArgumentParser(description="Local PDF editor web app")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8000, type=int)
    args = parser.parse_args()

    WORK_DIR.mkdir(exist_ok=True)
    server = ThreadingHTTPServer((args.host, args.port), PdfEditorHandler)
    print(f"PDF editor running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
