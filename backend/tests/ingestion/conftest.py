from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "ingestion"
PUBLIC_IP = "93.184.216.34"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def public_resolver() -> Callable[[str], list[str]]:
    """Fake resolver: every name resolves to one public IP (no real DNS)."""

    def resolve(host: str) -> list[str]:
        return [PUBLIC_IP]

    return resolve
