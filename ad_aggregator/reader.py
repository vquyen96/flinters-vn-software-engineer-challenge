"""Header validation, row parsing and streaming aggregation of one byte range."""

import csv
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from operator import itemgetter
from pathlib import Path
from typing import BinaryIO

from ad_aggregator.models import CENTS_PER_DOLLAR, CampaignTotals, MalformedReason, RangeResult

REQUIRED_COLUMNS = ("campaign_id", "date", "impressions", "clicks", "spend", "conversions")
PARSED_COLUMNS = ("campaign_id", "impressions", "clicks", "spend", "conversions")
"""Columns whose values are read; `date` must exist in the header but is never read."""
UTF8_BOM = b"\xef\xbb\xbf"
LINE_ENDINGS = b"\r\n"
MAX_LINE_BYTES = 1024 * 1024
"""Lines are read in pieces of at most this size, so memory stays bounded on any input."""
MAX_SPEND_DECIMALS = 2

Record = tuple[bytes, int, int, int, int]
"""campaign_id, impressions, clicks, spend_cents, conversions"""


class InputFormatError(Exception):
    """The input file cannot be processed as a whole (empty file, unusable header)."""


@dataclass(frozen=True, slots=True)
class ColumnLayout:
    """Index of each REQUIRED_COLUMNS entry in a row, and the header's total column count."""

    positions: tuple[int, ...]
    width: int

    @classmethod
    def from_columns(cls, columns: Sequence[str]) -> "ColumnLayout":
        """Map required columns by name; extra columns are ignored."""
        missing = [name for name in REQUIRED_COLUMNS if name not in columns]
        if missing:
            raise InputFormatError(f"missing required columns: {', '.join(missing)}")
        duplicated = [name for name in REQUIRED_COLUMNS if columns.count(name) > 1]
        if duplicated:
            raise InputFormatError(f"duplicated required columns: {', '.join(duplicated)}")
        if not columns[-1]:
            raise InputFormatError("header ends with a comma, so its last column has no name")
        return cls(tuple(columns.index(name) for name in REQUIRED_COLUMNS), len(columns))

    def position(self, name: str) -> int:
        return self.positions[REQUIRED_COLUMNS.index(name)]


@dataclass(frozen=True, slots=True)
class CsvHeader:
    layout: ColumnLayout
    data_start: int
    """Byte offset of the first data line."""


def read_header(path: Path) -> CsvHeader:
    """Read the header line and map the required columns by name."""
    with path.open("rb") as file:
        raw = file.readline(MAX_LINE_BYTES)
    if not raw:
        raise InputFormatError(f"{path} is empty")
    if _is_truncated(raw):
        raise InputFormatError(f"no line break in the first {MAX_LINE_BYTES:,} bytes of {path}")
    fields = split_quoted(raw.removeprefix(UTF8_BOM).rstrip(LINE_ENDINGS))
    if fields is None:
        raise InputFormatError("header has invalid quoting")
    columns = [field.decode("utf-8", errors="replace").strip() for field in fields]
    return CsvHeader(ColumnLayout.from_columns(columns), len(raw))


def parse_cents(value: bytes) -> int | None:
    """Parse a non-negative amount with at most two decimals into integer cents."""
    whole, dot, fraction = value.partition(b".")
    if not whole.isdigit():
        return None
    if dot and not (fraction.isdigit() and len(fraction) <= MAX_SPEND_DECIMALS):
        return None
    return int(whole) * CENTS_PER_DOLLAR + int(fraction.ljust(MAX_SPEND_DECIMALS, b"0"))


def split_quoted(line: bytes) -> list[bytes] | None:
    """Split a line containing quotes by CSV rules; None when the quoting is invalid."""
    text = line.decode("utf-8", errors="surrogateescape")
    try:
        row = next(csv.reader([text], strict=True))
    except csv.Error:
        return None
    return [field.encode("utf-8", errors="surrogateescape") for field in row]


def strip_counts(*values: bytes) -> tuple[bytes, ...] | None:
    """Retry integer fields without surrounding whitespace; None if still not digits."""
    stripped = tuple(value.strip() for value in values)
    return stripped if all(value.isdigit() for value in stripped) else None


def is_valid_campaign_id(value: bytes) -> bool:
    """Non-empty once surrounding whitespace is removed, and valid UTF-8."""
    if not value.strip():
        return False
    try:
        value.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


class RecordParser:
    """Parse data lines whose columns follow a given layout.

    The common case (no quotes, bare digits) stays on a fast path; quoted lines and
    numbers padded with whitespace take a slower path only when the fast checks fail.
    """

    __slots__ = ("_select_fields", "_width")

    def __init__(self, layout: ColumnLayout) -> None:
        self._select_fields = itemgetter(*(layout.position(name) for name in PARSED_COLUMNS))
        self._width = layout.width

    def parse(self, line: bytes) -> Record | MalformedReason:
        """Parse one data line without its line ending."""
        fields = line.split(b",") if b'"' not in line else split_quoted(line)
        if fields is None:
            return MalformedReason.INVALID_QUOTING
        if len(fields) != self._width:
            return MalformedReason.WRONG_COLUMN_COUNT
        campaign_id, impressions, clicks, spend, conversions = self._select_fields(fields)
        if not (impressions.isdigit() and clicks.isdigit() and conversions.isdigit()):
            counts = strip_counts(impressions, clicks, conversions)
            if counts is None:
                return MalformedReason.INVALID_INTEGER
            impressions, clicks, conversions = counts
        spend_cents = parse_cents(spend)
        if spend_cents is None:
            spend_cents = parse_cents(spend.strip())
            if spend_cents is None:
                return MalformedReason.INVALID_SPEND
        return campaign_id, int(impressions), int(clicks), spend_cents, int(conversions)


def aggregate_range(path: Path, start: int, end: int, layout: ColumnLayout) -> RangeResult:
    """Aggregate every line whose first byte lies in [start, end).

    start must be at or after the header's data_start, otherwise the header line is
    read as a data row.
    """
    result = RangeResult()
    parser = RecordParser(layout)
    with path.open("rb") as file:
        position = _align_to_line_start(file, start)
        for line in iter(partial(file.readline, MAX_LINE_BYTES), b""):
            if position >= end:
                break
            position += len(line)
            result.lines_read += 1
            if len(line) == MAX_LINE_BYTES and not line.endswith(b"\n"):
                position += _skip_rest_of_line(file)
                result.record_malformed(MalformedReason.LINE_TOO_LONG, line)
            else:
                _consume_line(result, parser, line.rstrip(LINE_ENDINGS))
    return result


def _is_truncated(line: bytes) -> bool:
    """True when readline stopped at MAX_LINE_BYTES before reaching the line break."""
    return len(line) == MAX_LINE_BYTES and not line.endswith(b"\n")


def _skip_rest_of_line(file: BinaryIO) -> int:
    """Read past the next line break in bounded pieces; return the number of bytes skipped."""
    skipped = 0
    while piece := file.readline(MAX_LINE_BYTES):
        skipped += len(piece)
        if piece.endswith(b"\n"):
            break
    return skipped


def _align_to_line_start(file: BinaryIO, start: int) -> int:
    """Move to the first line starting at or after start; return its offset."""
    if start == 0:
        return 0
    file.seek(start - 1)
    return start - 1 + _skip_rest_of_line(file)


def _consume_line(result: RangeResult, parser: RecordParser, line: bytes) -> None:
    record = parser.parse(line)
    if isinstance(record, MalformedReason):
        if line.strip():
            result.record_malformed(record, line)
        else:
            result.blank_lines += 1
        return
    campaign_id, impressions, clicks, spend_cents, conversions = record
    totals = result.totals.get(campaign_id)
    if totals is None:
        if not is_valid_campaign_id(campaign_id):
            result.record_malformed(MalformedReason.INVALID_CAMPAIGN_ID, line)
            return
        totals = result.totals[campaign_id] = CampaignTotals()
    totals.add(impressions, clicks, spend_cents, conversions)
    result.valid_rows += 1
