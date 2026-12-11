import io

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from utils.file_extract import (
    MAX_UPLOAD_BYTES,
    FileExtractionError,
    extract_uploaded_file,
    safe_filename,
    supported_extension,
)


def _pdf_bytes(text: str = "Hello PDF") -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    resources = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
    })
    page[NameObject("/Resources")] = writer._add_object(resources)
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 14 Tf 20 170 Td ({text}) Tj ET".encode())
    page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_filename_helpers_strip_paths_and_validate_extension():
    assert safe_filename(r"C:\docs\会议 记录.md") == "会议 记录.md"
    assert supported_extension("报告.PDF") == ".pdf"
    with pytest.raises(FileExtractionError, match="仅支持"):
        supported_extension("notes.docx")
    with pytest.raises(FileExtractionError, match="文件名"):
        safe_filename("..")


@pytest.mark.asyncio
async def test_extract_markdown_and_gb18030_text():
    text, title = await extract_uploaded_file(
        r"docs\会议 记录.md", "# 会议记录\n\n讨论了发布计划。".encode("utf-8")
    )
    assert title == "会议 记录"
    assert text == "# 会议记录\n\n讨论了发布计划。"

    text, title = await extract_uploaded_file("笔记.txt", "中文正文".encode("gb18030"))
    assert title == "笔记"
    assert text == "中文正文"


@pytest.mark.asyncio
async def test_extract_pdf_text():
    text, title = await extract_uploaded_file("产品手册.pdf", _pdf_bytes())
    assert "Hello PDF" in text
    assert title == "产品手册"


@pytest.mark.asyncio
async def test_reject_empty_unsupported_and_oversized_files(monkeypatch):
    with pytest.raises(FileExtractionError, match="仅支持"):
        await extract_uploaded_file("notes.docx", b"content")
    with pytest.raises(FileExtractionError, match="为空"):
        await extract_uploaded_file("notes.txt", b"")
    with pytest.raises(FileExtractionError, match="OCR"):
        await extract_uploaded_file("blank.pdf", _pdf_bytes(""))

    monkeypatch.setattr("utils.file_extract.MAX_UPLOAD_BYTES", 4)
    with pytest.raises(FileExtractionError, match="MB 限制"):
        await extract_uploaded_file("notes.txt", b"12345")
    assert MAX_UPLOAD_BYTES > 4
