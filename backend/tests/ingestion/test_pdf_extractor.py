from __future__ import annotations

import pymupdf  # test-only (AGPL): generates fixture PDFs; app code uses pypdfium2
import pytest

from app.ingestion import ExtractionError, extract_pdf, validate_pdf_bytes


def make_pdf(pages: list[str], *, title: str | None = None, creation: str | None = None, **save_kw) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 100), text, fontsize=12)
    meta = {}
    if title is not None:
        meta["title"] = title
    if creation is not None:
        meta["creationDate"] = creation
    if meta:
        doc.set_metadata(meta)
    data = doc.tobytes(**save_kw)
    doc.close()
    return data


def test_multi_page_numbers_are_one_based() -> None:
    data = make_pdf(["Battery life is 12 hours.", "Price is 199 dollars.", "Warranty is 24 months."])
    doc = extract_pdf(data)
    pages = {b.page_number: b.text for b in doc.blocks}
    assert set(pages) == {1, 2, 3}
    assert "12 hours" in pages[1]
    assert "199" in pages[2]
    assert "24 months" in pages[3]
    assert all(b.section_title is None for b in doc.blocks)
    assert [b.page_number for b in doc.blocks] == sorted(b.page_number for b in doc.blocks)


def test_metadata_title_used_but_creation_date_is_not_published_at() -> None:
    data = make_pdf(["Hello world text"], title="Spec Sheet", creation="D:20240301120000+00'00'")
    doc = extract_pdf(data)
    assert doc.title == "Spec Sheet"
    assert doc.published_at is None
    assert doc.publisher is None
    assert any("2024-03-01" in w and "not treated as a publication date" in w for w in doc.warnings)


def test_no_metadata_gives_none() -> None:
    doc = extract_pdf(make_pdf(["Hello world text"]))
    assert doc.title is None
    assert doc.published_at is None


@pytest.mark.parametrize("raw", ["D:2024", "D:202403", "garbage", "D:20241345"])
def test_partial_or_invalid_pdf_dates_give_no_published_at_or_warning(raw: str) -> None:
    doc = extract_pdf(make_pdf(["Hello world text"], creation=raw))
    assert doc.published_at is None
    assert not any("creation date" in w for w in doc.warnings)


def test_blank_page_in_middle_gives_warning_not_error() -> None:
    doc = extract_pdf(make_pdf(["First page text", "", "Third page text"]))
    assert {b.page_number for b in doc.blocks} == {1, 3}
    assert any("page 2" in w for w in doc.warnings)


def test_encrypted_pdf() -> None:
    data = make_pdf(
        ["Secret text"],
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw="user-secret",
        owner_pw="owner-secret",
    )
    validate_pdf_bytes(data)
    with pytest.raises(ExtractionError) as exc:
        extract_pdf(data)
    assert exc.value.code == "encrypted_pdf"


def test_scanned_pdf_without_text_layer() -> None:
    data = make_pdf(["", ""])  # pages exist but carry no text
    with pytest.raises(ExtractionError) as exc:
        extract_pdf(data)
    assert exc.value.code == "no_text"
    assert "OCR" in exc.value.message


def test_image_only_pdf_has_no_text() -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 50), False)
    pix.clear_with(200)
    page.insert_image(page.rect, pixmap=pix)
    data = doc.tobytes()
    with pytest.raises(ExtractionError) as exc:
        extract_pdf(data)
    assert exc.value.code == "no_text"


@pytest.mark.parametrize("data", [b"", b"<html>not a pdf</html>", b"PK\x03\x04zip", b"x" * 2000 + b"%PDF-1.4"])
def test_bad_signature(data: bytes) -> None:
    with pytest.raises(ExtractionError) as exc:
        validate_pdf_bytes(data)
    assert exc.value.code == "bad_pdf"
    with pytest.raises(ExtractionError):
        extract_pdf(data)


def test_signature_within_first_1024_bytes_is_accepted() -> None:
    validate_pdf_bytes(b"junk" * 100 + b"%PDF-1.7\n")


def test_oversize_rejected() -> None:
    with pytest.raises(ExtractionError) as exc:
        validate_pdf_bytes(b"%PDF-1.4" + b"0" * 100, max_bytes=50)
    assert exc.value.code == "too_large"
    validate_pdf_bytes(b"%PDF-1.4" + b"0" * 10, max_bytes=50)


def test_corrupt_pdf_body_is_bad_pdf() -> None:
    with pytest.raises(ExtractionError) as exc:
        extract_pdf(b"%PDF-1.4\nthis is not really a pdf at all")
    assert exc.value.code in {"bad_pdf", "no_text"}


def test_page_limit_adds_warning() -> None:
    data = make_pdf(["Page one text", "Page two text", "Page three text"])
    doc = extract_pdf(data, max_pages=2)
    assert {b.page_number for b in doc.blocks} == {1, 2}
    assert any("first 2 of 3" in w for w in doc.warnings)
