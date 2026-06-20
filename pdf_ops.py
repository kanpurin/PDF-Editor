from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from uuid import uuid4
import copy
import re

from pypdf import PdfReader, PdfWriter


SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True)
class UploadedPdf:
    file_id: str
    filename: str
    path: Path
    page_count: int


def safe_filename(filename: str) -> str:
    cleaned = SAFE_NAME_RE.sub("_", Path(filename).name).strip("._")
    return cleaned or "document.pdf"


def save_uploaded_pdf(upload_dir: Path, filename: str, content: bytes) -> UploadedPdf:
    upload_dir.mkdir(parents=True, exist_ok=True)
    file_id = uuid4().hex
    safe_name = safe_filename(filename)
    target = upload_dir / f"{file_id}_{safe_name}"
    target.write_bytes(content)

    try:
        reader = PdfReader(str(target))
        page_count = len(reader.pages)
    except Exception:
        target.unlink(missing_ok=True)
        raise ValueError(f"{filename} is not a readable PDF.")

    if page_count == 0:
        target.unlink(missing_ok=True)
        raise ValueError(f"{filename} has no pages.")

    return UploadedPdf(
        file_id=file_id,
        filename=safe_name,
        path=target,
        page_count=page_count,
    )


def build_initial_page_plan(files: Iterable[UploadedPdf]) -> list[dict]:
    pages: list[dict] = []
    for pdf in files:
        for index in range(pdf.page_count):
            pages.append(
                {
                    "fileId": pdf.file_id,
                    "fileName": pdf.filename,
                    "pageIndex": index,
                    "pageNumber": index + 1,
                    "rotation": 0,
                }
            )
    return pages


def build_pdf(upload_dir: Path, page_plan: list[dict], output_path: Path) -> int:
    if not page_plan:
        raise ValueError("At least one page is required.")

    source_paths = {
        path.name.split("_", 1)[0]: path
        for path in upload_dir.iterdir()
        if path.is_file()
    }
    readers: dict[str, PdfReader] = {}
    writer = PdfWriter()

    for item in page_plan:
        file_id = str(item.get("fileId", ""))
        source = source_paths.get(file_id)
        if source is None:
            raise ValueError("A source PDF is missing. Please upload the files again.")

        reader = readers.setdefault(file_id, PdfReader(str(source)))
        page_index = int(item.get("pageIndex", -1))
        if page_index < 0 or page_index >= len(reader.pages):
            raise ValueError("A page index is out of range.")

        page = copy.copy(reader.pages[page_index])
        rotation = normalize_rotation(item.get("rotation", 0))
        if rotation:
            page.rotate(rotation)
        writer.add_page(page)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("wb") as output:
        writer.write(output)

    return len(writer.pages)


def normalize_rotation(value: object) -> int:
    try:
        rotation = int(value)
    except (TypeError, ValueError):
        rotation = 0
    return rotation % 360
