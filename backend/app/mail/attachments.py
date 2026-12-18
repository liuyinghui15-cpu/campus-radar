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
MAX_XLSX_EXPANDED_BYTES = 30_000_000
MAX_XLSX_ROWS = 10_000
MAX_XLSX_CELLS = 200_000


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


def _xlsx_segments(data: bytes) -> list[dict]:
    namespace = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel_namespace = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        names = set(book.namelist())
        expanded = 0

        def read_xml(name: str) -> bytes:
            nonlocal expanded
            info = book.getinfo(name)
            expanded += info.file_size
            if expanded > MAX_XLSX_EXPANDED_BYTES:
                raise ValueError("expanded_size_limit")
            xml = book.read(info)
            if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
                raise ValueError("unsupported_xml")
            return xml

        workbook = ElementTree.fromstring(read_xml("xl/workbook.xml"))
        relationships = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rels = ElementTree.fromstring(read_xml("xl/_rels/workbook.xml.rels"))
            relationships = {item.attrib.get("Id"): item.attrib.get("Target") for item in rels}
        shared_strings = []
        if "xl/sharedStrings.xml" in names:
            shared = ElementTree.fromstring(read_xml("xl/sharedStrings.xml"))
            for item in shared.findall(f"{{{namespace}}}si"):
                shared_strings.append("".join(node.text or "" for node in item.findall(f".//{{{namespace}}}t")))
        sheets = workbook.findall(f".//{{{namespace}}}sheet")
        if not sheets:
            sheets = []
            for name in sorted(names):
                if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name):
                    sheets.append(ElementTree.Element("sheet", {"name": Path(name).stem}))
        rows_seen = 0
        cells_seen = 0
        segments = []
        for sheet in sheets:
            sheet_name = sheet.attrib.get("name", "Sheet")
            target = relationships.get(sheet.attrib.get(f"{{{rel_namespace}}}id"))
            if target:
                target = target.lstrip("/")
                if not target.startswith("xl/"):
                    target = "xl/" + target
            else:
                target = f"xl/worksheets/{sheet_name}.xml"
            if target not in names:
                continue
            root = ElementTree.fromstring(read_xml(target))
            lines = []
            for row in root.findall(f".//{{{namespace}}}row"):
                rows_seen += 1
                if rows_seen > MAX_XLSX_ROWS:
                    raise ValueError("row_limit")
                values = []
                for cell in row.findall(f"{{{namespace}}}c"):
                    cells_seen += 1
                    if cells_seen > MAX_XLSX_CELLS:
                        raise ValueError("cell_limit")
                    cell_type = cell.attrib.get("t")
                    value = ""
                    if cell_type == "inlineStr":
                        value = "".join(node.text or "" for node in cell.findall(f".//{{{namespace}}}t"))
                    else:
                        raw = cell.find(f"{{{namespace}}}v")
                        value = (raw.text or "") if raw is not None else ""
                        if cell_type == "s" and value:
                            try:
                                index = int(value)
                            except ValueError:
                                value = ""
                            else:
                                value = shared_strings[index] if 0 <= index < len(shared_strings) else ""
                    if value.strip():
                        reference = cell.attrib.get("r", "")
                        values.append(f"{reference}={value}" if reference else value)
                if values:
                    lines.append("\t".join(values))
            if lines:
                segments.append({"location": f"工作表 {sheet_name}", "text": "\n".join(lines), "method": "text"})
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
        elif suffix == ".xlsx" or part.get_content_type() == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":
            segments = _xlsx_segments(data)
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
