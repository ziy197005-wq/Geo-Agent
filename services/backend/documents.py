"""Bounded document extraction. Offsets are Unicode characters within a page."""
import io
import zipfile
from pathlib import Path

from defusedxml import ElementTree
from pypdf import PdfReader

LIMIT = 12 * 1024 * 1024
TEXT_LIMIT = 800_000
TYPES = (".pdf", ".docx", ".txt", ".md", ".markdown")


def extract(name, raw):
    suffix = Path(name).suffix.lower()
    if suffix not in TYPES or not 0 < len(raw) <= LIMIT:
        raise ValueError("请选择 12 MiB 以内的 PDF、DOCX、TXT 或 Markdown")
    pages = []
    total = 0

    def add(text):
        nonlocal total
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
        total += len(text)
        if total > TEXT_LIMIT:
            raise ValueError("正文超过 80 万字符，请分册导入")
        pages.append(text)

    if suffix == ".pdf":
        pdf = PdfReader(io.BytesIO(raw), strict=False)
        if pdf.is_encrypted or len(pdf.pages) > 400:
            raise ValueError("不支持加密或超过 400 页的 PDF")
        for page in pdf.pages:
            add(page.extract_text() or "")
    elif suffix == ".docx":
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > 16 * 1024 * 1024:
                raise ValueError("文档解压后过大")
            xml = ElementTree.fromstring(archive.read(info))
            ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            add("\n".join("".join(t.text or "" for t in p.iter(ns + "t"))
                          for p in xml.iter(ns + "p")))
    else:
        try:
            add(raw.decode("utf-8-sig"))
        except UnicodeDecodeError:
            add(raw.decode("gb18030"))
    if not any(page.strip() for page in pages):
        raise ValueError("未识别到正文，扫描件请先进行 OCR")
    return pages


def split(pages, options):
    size, overlap, parent = (options.get(k) for k in ("size", "overlap", "parent"))
    if (any(type(x) is not int for x in (size, overlap, parent))
            or not 64 <= size <= 2048 or not 0 <= overlap <= size // 2
            or parent != 0 and not size < parent <= 8192):
        raise ValueError("子块 64–2048 字，重叠不超过一半，父块需更长且不超过 8192 字")
    result = []
    for page, text in enumerate(pages, 1):
        for base in range(0, len(text), parent or len(text) or 1):
            end = min(base + parent, len(text)) if parent else len(text)
            for start in range(base, end, size - overlap):
                stop = min(end, start + size)
                if text[start:stop].strip():
                    result.append(dict(page=page, start=start, stop=stop,
                                       parentStart=base if parent else None,
                                       parentEnd=end if parent else None))
                if stop == end:
                    break
    return result
