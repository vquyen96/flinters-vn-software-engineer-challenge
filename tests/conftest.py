from collections.abc import Callable
from pathlib import Path

import pytest

HEADER = "campaign_id,date,impressions,clicks,spend,conversions"

CsvWriter = Callable[..., Path]


@pytest.fixture
def write_csv(tmp_path: Path) -> CsvWriter:
    """Write a CSV with the expected header followed by the given data lines."""

    def write(lines: list[str], newline: str = "\r\n", header: str = HEADER) -> Path:
        path = tmp_path / "input.csv"
        path.write_bytes("".join(f"{line}{newline}" for line in [header, *lines]).encode())
        return path

    return write
