from __future__ import annotations

import mimetypes
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
TEXT_SUFFIXES = {".txt", ".md"}


@dataclass(frozen=True)
class ExtractedImage:
    name: str
    mime_type: str
    data: bytes


@dataclass(frozen=True)
class ExtractedFile:
    source_path: Path
    text: str = ""
    images: tuple[ExtractedImage, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)


def extract_file(path: str | Path) -> ExtractedFile:
    source_path = Path(path)
    suffix = source_path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        return ExtractedFile(source_path, text=_read_text(source_path))
    if suffix == ".docx":
        return _extract_docx(source_path)
    if suffix == ".pdf":
        return _extract_pdf(source_path)
    if suffix in IMAGE_SUFFIXES:
        mime_type = mimetypes.guess_type(source_path.name)[0] or "image/png"
        return ExtractedFile(
            source_path,
            images=(ExtractedImage(source_path.name, mime_type, source_path.read_bytes()),),
        )
    return ExtractedFile(
        source_path,
        warnings=(f"暂不支持的文件类型：{suffix or '无扩展名'}",),
    )


def _read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="ignore")


def _extract_docx(path: Path) -> ExtractedFile:
    document = Document(str(path))
    text_parts: list[str] = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if text:
            text_parts.append(text)
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                text_parts.append(" | ".join(cells))

    images: list[ExtractedImage] = []
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if not name.startswith("word/media/"):
                continue
            suffix = Path(name).suffix.lower()
            if suffix not in IMAGE_SUFFIXES:
                continue
            mime_type = mimetypes.guess_type(name)[0] or "image/png"
            images.append(ExtractedImage(Path(name).name, mime_type, archive.read(name)))
    return ExtractedFile(path, text="\n".join(text_parts), images=tuple(images))


def _extract_pdf(path: Path) -> ExtractedFile:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ExtractedFile(
            path,
            warnings=("PDF 文本提取需要安装 pypdf：pip install -r requirements.txt",),
        )

    reader = PdfReader(str(path))
    pages: list[str] = []
    for index, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append(f"【第 {index} 页】\n{text}")
    return ExtractedFile(path, text="\n\n".join(pages))
