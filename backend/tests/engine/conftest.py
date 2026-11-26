from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.engine import ChunkInput

GOLDEN_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "golden" / "cases.json"


def load_golden_cases() -> list[dict[str, Any]]:
    with GOLDEN_PATH.open(encoding="utf-8") as fh:
        return json.load(fh)["cases"]


def chunks_for_case(case: dict[str, Any]) -> list[ChunkInput]:
    out: list[ChunkInput] = []
    for src in case["sources"]:
        for i, ch in enumerate(src["chunks"]):
            out.append(ChunkInput(
                chunk_id=f"{src['source_id']}-c{i}",
                source_id=src["source_id"],
                snapshot_id=f"{src['source_id']}-snap",
                text=ch["text"],
                page_number=ch.get("page_number"),
                section_title=ch.get("section_title"),
                source_published_at=src.get("published_at"),
                source_label=src.get("label", src["source_id"]),
            ))
    return out


def make_chunk(text: str, *, source_id: str = "S1", chunk_id: str = "c0",
               section_title: str | None = None, published_at: str | None = None,
               label: str | None = None) -> ChunkInput:
    return ChunkInput(chunk_id=chunk_id, source_id=source_id, snapshot_id=f"{source_id}-snap",
                      text=text, page_number=None, section_title=section_title,
                      source_published_at=published_at, source_label=label or source_id)


@pytest.fixture
def chunk_factory():
    return make_chunk
