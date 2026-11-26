from __future__ import annotations

import hashlib

import pytest

from app.ingestion import ExtractedDocument, TextBlock, chunk_document, content_hash


def doc_of(*blocks: TextBlock) -> ExtractedDocument:
    return ExtractedDocument(title=None, publisher=None, published_at=None, blocks=list(blocks), warnings=[])


def test_never_crosses_page_boundaries() -> None:
    doc = doc_of(
        TextBlock("page one a", 1, None),
        TextBlock("page one b", 1, None),
        TextBlock("page two a", 2, None),
        TextBlock("page three", 3, None),
    )
    chunks = chunk_document(doc, max_chars=1000)
    assert [(c.page_number, c.text) for c in chunks] == [
        (1, "page one a\npage one b"),
        (2, "page two a"),
        (3, "page three"),
    ]
    assert [c.chunk_index for c in chunks] == [0, 1, 2]


def test_never_crosses_section_boundaries() -> None:
    doc = doc_of(TextBlock("a", None, "S1"), TextBlock("b", None, "S2"), TextBlock("c", None, "S2"))
    chunks = chunk_document(doc)
    assert [(c.section_title, c.text) for c in chunks] == [("S1", "a"), ("S2", "b\nc")]


def test_packing_respects_max_chars() -> None:
    doc = doc_of(*[TextBlock("x" * 40, 1, None) for _ in range(5)])
    chunks = chunk_document(doc, max_chars=100)
    assert all(len(c.text) <= 100 for c in chunks)
    assert [c.text.count("x" * 40) for c in chunks] == [2, 2, 1]


def test_long_block_split_on_sentence_boundaries() -> None:
    sentences = [f"Sentence number {i} is here." for i in range(20)]
    doc = doc_of(TextBlock(" ".join(sentences), 4, "Intro"))
    chunks = chunk_document(doc, max_chars=100)
    assert len(chunks) > 1
    assert all(len(c.text) <= 100 for c in chunks)
    assert all(c.page_number == 4 and c.section_title == "Intro" for c in chunks)
    for c in chunks:
        assert c.text.endswith(".")  # split only after full sentences
        assert c.text.startswith("Sentence")
    assert " ".join(c.text for c in chunks) == " ".join(sentences)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))


def test_decimal_numbers_not_split() -> None:
    text = "Battery lasts 3.5 hours. " + "Filler words here. " * 10
    chunks = chunk_document(doc_of(TextBlock(text, 1, None)), max_chars=60)
    assert any("3.5 hours." in c.text for c in chunks)


def test_oversized_sentence_falls_back_to_words_then_hard_cut() -> None:
    words = " ".join(["word"] * 50)
    chunks = chunk_document(doc_of(TextBlock(words, None, None)), max_chars=30)
    assert all(len(c.text) <= 30 for c in chunks)
    assert " ".join(c.text for c in chunks) == words
    blob = "z" * 95
    chunks = chunk_document(doc_of(TextBlock(blob, None, None)), max_chars=40)
    assert [len(c.text) for c in chunks] == [40, 40, 15]


def test_long_block_does_not_merge_with_neighbours() -> None:
    doc = doc_of(
        TextBlock("short before", 1, None),
        TextBlock("Long one. " * 30, 1, None),
        TextBlock("short after", 1, None),
    )
    chunks = chunk_document(doc, max_chars=50)
    assert chunks[0].text == "short before"
    assert chunks[-1].text == "short after"
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))


def test_empty_and_blank_blocks() -> None:
    assert chunk_document(doc_of()) == []
    assert chunk_document(doc_of(TextBlock("   ", 1, None))) == []


def test_invalid_max_chars() -> None:
    with pytest.raises(ValueError):
        chunk_document(doc_of(TextBlock("a", 1, None)), max_chars=0)


def test_deterministic() -> None:
    doc = doc_of(*[TextBlock(f"Block {i}. Another sentence.", i % 3, None) for i in range(10)])
    assert chunk_document(doc, max_chars=40) == chunk_document(doc, max_chars=40)


# -------------------------------------------------------------- content_hash


def test_hash_is_sha256_of_normalized_text() -> None:
    expected = hashlib.sha256(b"hello world foo").hexdigest()
    assert content_hash("  hello \n world\t foo ") == expected
    assert content_hash("hello world foo") == expected


def test_hash_stable_across_whitespace_and_block_layout() -> None:
    a = doc_of(TextBlock("Price is   $10.", 1, None), TextBlock("Battery: 12 hours", 2, "S"))
    b = doc_of(TextBlock("Price is $10. Battery:\n12 hours", None, None))
    assert content_hash(a) == content_hash(b) == content_hash("Price is $10. Battery: 12 hours")


def test_hash_changes_with_content() -> None:
    assert content_hash("battery 12 hours") != content_hash("battery 18 hours")
    assert content_hash("a b") != content_hash("ab")


def test_hash_of_chunks_matches_document_when_not_split() -> None:
    doc = doc_of(TextBlock("one two", 1, None), TextBlock("three", 2, None))
    assert content_hash(chunk_document(doc)) == content_hash(doc)


def test_hash_is_hex_64() -> None:
    h = content_hash("x")
    assert len(h) == 64 and int(h, 16) >= 0
