from itertools import count
from pathlib import Path

import pytest

from tests.helpers import HEADER, CsvWriter


@pytest.fixture
def write_csv(tmp_path: Path) -> CsvWriter:
    """Write a CSV with the given header and data lines; every call gets a new file."""
    names = (f"input{index}.csv" for index in count())

    def write(lines: list[str], newline: str = "\r\n", header: str = HEADER) -> Path:
        path = tmp_path / next(names)
        path.write_bytes("".join(f"{line}{newline}" for line in [header, *lines]).encode())
        return path

    return write
