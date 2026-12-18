"""Bounded MIME attachment text extraction, including locally recognised images."""

from __future__ import annotations

import hashlib
import io
import re
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree

MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024
MAX_TEXT_CHARS = 180_000
MAX_MAIL_ATTACHMENT_CHARS = 180_000
MAX_PAGES = 30
MAX_OCR_INPUT_PIXELS = 64_000_000
MAX_OCR_IMAGE_EDGE = 2400


def _ocr_image(data: bytes) -> str:
    from PIL import Image, ImageOps

    from ..wecom_local import recognize_path_map

    with tempfile.TemporaryDirectory(prefix="campus-attachment-") as directory:
        image = Path(directory) / "image.png"
        with Image.open(io.BytesIO(data)) as source:
            if source.width * source.height > MAX_OCR_INPUT_PIXELS:
                raise ValueError("image_dimensions_limit")
            # JPEG draft decoding reduces memory before resizing large posters.
            source.draft("RGB", (MAX_OCR_IMAGE_EDGE, MAX_OCR_IMAGE_EDGE))
            with ImageOps.exif_transpose(source) as oriented:
                oriented.thumbnail((MAX_OCR_IMAGE_EDGE, MAX_OCR_IMAGE_EDGE), Image.Resampling.LANCZOS)
                with oriented.convert("RGB") as normalized:
                    normalized.save(image, format="PNG")
        result = recognize_path_map({"attachment": str(image)}).get("attachment", {})
        if result.get("status") == "ocr-unavailable":
            raise ImportError("local_ocr_unavailable")
        if result.get("status") in {"ocr-failed", "image-unreadable"}:
            raise ValueError("local_ocr_failed")
        return str(result.get("text") or "").strip()


def _pdf_segments(data: bytes) -> list[dict]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("encrypted")
    if len(reader.pages) > MAX_PAGES:
        raise ValueError("page_limit")
    segments = []
    for index, page in enumerate(reader.pages):
        text = (page.extract_text() or "").strip()
        method = "text"
        if not text:
            import pypdfium2 as pdfium

            document = pdfium.PdfDocument(data)
            try:
                rendered = document[index]
                page_width, page_height = rendered.get_size()
                scale = min(1.5, 2400 / max(page_width, page_height))
                bitmap = rendered.render(scale=scale)
                try:
                    output = io.BytesIO()
                    bitmap.to_pil().save(output, format="PNG")
                    text = _ocr_image(output.getvalue())
                    method = "ocr"
                finally:
                    bitmap.close()
                    rendered.close()
            finally:
                document.close()
        segments.append({"location": f"第 {index + 1} 页", "text": text, "method": method})
    return segments


def _docx_segments(data: bytes) -> list[dict]:
    with zipfile.ZipFile(io.BytesIO(data)) as document:
        info = document.getinfo("word/document.xml")
        if info.file_size > MAX_ATTACHMENT_BYTES:
            raise ValueError("expanded_size_limit")
        xml = document.read(info)
    if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
        raise ValueError("unsupported_xml")
    root = ElementTree.fromstring(xml)
    namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    segments = []
    for index, paragraph in enumerate(root.findall(".//w:p", namespace)):
        text = "".join(node.text or "" for node in paragraph.findall(".//w:t", namespace)).strip()
        if text:
            segments.append({"location": f"第 {index + 1} 段", "text": text, "method": "text"})
    return segments


def extract_attachment(part, index: int, *, max_chars: int | None = None) -> dict:
    name = str(part.get_filename() or f"附件 {index}")
    name = re.sub(r"[\r\n\x00]", " ", name)[:240]
    data = part.get_payload(decode=True) or b""
    result = {
        "id": "att_" + hashlib.sha256(str(index).encode() + name.encode() + data).hexdigest()[:24],
        "name": name, "mime": part.get_content_type(), "size": len(data),
        "status": "unsupported", "segments": [], "unreadable_locations": [],
    }
    if max_chars is not None and max_chars <= 0:
        result["status"] = "mail_text_limit"
        return result
    if len(data) > MAX_ATTACHMENT_BYTES:
        result["status"] = "too_large"
        return result
    suffix = re.sub(r"\(\d+\)$", "", Path(name).suffix.lower())
    try:
        if suffix == ".pdf" or part.get_content_type() == "application/pdf":
            segments = _pdf_segments(data)
        elif suffix == ".docx":
            segments = _docx_segments(data)
        elif suffix in {".txt", ".csv", ".md"} or part.get_content_type() == "text/plain":
            try:
                text = data.decode(part.get_content_charset() or "utf-8-sig")
            except (UnicodeError, LookupError):
                text = data.decode("gb18030")
            segments = [{"location": "全文", "text": text, "method": "text"}]
        elif suffix in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"} or part.get_content_type() in {
            "image/png", "image/jpeg", "image/webp", "image/tiff", "image/bmp",
        }:
            text = _ocr_image(data)
            segments = [{"location": "图片", "text": text, "method": "ocr"}] if text else []
        else:
            return result
        if sum(len(segment["text"]) for segment in segments) > MAX_TEXT_CHARS:
            result["status"] = "text_limit"
            return result
        result["segments"] = [segment for segment in segments if segment["text"].strip()]
        result["unreadable_locations"] = [segment["location"] for segment in segments if not segment["text"].strip()]
        if max_chars is not None and len(attachment_body([result])) > max_chars:
            result["segments"] = []
            result["status"] = "mail_text_limit"
            return result
        result["status"] = ("parsed_partial" if result["unreadable_locations"] else "parsed") if result["segments"] else "no_readable_text"
    except ImportError:
        result["status"] = "dependency_unavailable"
    except Exception:
        result["status"] = "parse_failed"
    return result


def attachment_body(attachments: list[dict]) -> str:
    sections = []
    for attachment in attachments:
        for segment in attachment["segments"]:
            annotation = " · 本机识别，需人工核对" if segment["method"] == "ocr" else ""
            sections.append(f"【附件 {attachment['name']} · {segment['location']}{annotation}】\n{segment['text']}")
    return "\n\n".join(sections)
