from pathlib import Path

import pytest

from ad_aggregator import reader
from ad_aggregator.models import CampaignTotals, MalformedReason, RangeResult
from ad_aggregator.reader import (
    MAX_LINE_BYTES,
    REQUIRED_COLUMNS,
    ColumnLayout,
    InputFormatError,
    RecordParser,
    aggregate_range,
    parse_cents,
    read_header,
)
from tests.helpers import HEADER, CsvWriter

STANDARD_PARSER = RecordParser(ColumnLayout.from_columns(REQUIRED_COLUMNS))
SHUFFLED_HEADER = "spend,note,campaign_id,conversions,date,clicks,impressions"


def _aggregate_whole(path: Path) -> RangeResult:
    header = read_header(path)
    return aggregate_range(path, header.data_start, path.stat().st_size, header.layout)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (b"64.29", 6429),
        (b"964.6", 96460),
        (b"5", 500),
        (b"0.05", 5),
        (b"0", 0),
        (b"1.234", None),
        (b"-1.00", None),
        (b"+1.00", None),
        (b"1.", None),
        (b".5", None),
        (b"1e3", None),
        (b" 1.00", None),
        (b"abc", None),
        (b"", None),
    ],
)
def test_parse_cents(value: bytes, expected: int | None) -> None:
    assert parse_cents(value) == expected


@pytest.mark.parametrize(
    ("line", "record"),
    [
        (b"CMP001,2025-01-01,12000,300,45.50,12", (b"CMP001", 12000, 300, 4550, 12)),
        (b"CMP001,not a date,10,2,1.00,1", (b"CMP001", 10, 2, 100, 1)),
        (b"CMP001,,10,2,1.00,1", (b"CMP001", 10, 2, 100, 1)),
        (b"CMP001,2025-01-01,1,2,1.00,1", (b"CMP001", 1, 2, 100, 1)),
        (b'"CMP001",2025-01-01,"10","2","1.00","1"', (b"CMP001", 10, 2, 100, 1)),
        (b'"CMP,""001""",2025-01-01,10,2,1.00,1', (b'CMP,"001"', 10, 2, 100, 1)),
        (b"CMP001,2025-01-01, 10 ,\t2,1.00 , 1", (b"CMP001", 10, 2, 100, 1)),
        (b" CMP001 ,2025-01-01,10,2,1.00,1", (b" CMP001 ", 10, 2, 100, 1)),
    ],
    ids=[
        "plain",
        "any-date",
        "empty-date",
        "clicks-above-impressions",
        "quoted-fields",
        "quoted-comma-and-escaped-quote",
        "numbers-padded-with-whitespace",
        "campaign-id-kept-raw-until-merge",
    ],
)
def test_record_parser_accepts_unambiguous_rows(line: bytes, record: tuple[object, ...]) -> None:
    assert STANDARD_PARSER.parse(line) == record


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        (b'"CMP001,2025-01-01,1,1,1.00,1', MalformedReason.INVALID_QUOTING),
        (b'"CMP001"x,2025-01-01,1,1,1.00,1', MalformedReason.INVALID_QUOTING),
        (b"CMP001,2025-01-01,1,1,1.00", MalformedReason.WRONG_COLUMN_COUNT),
        (b"CMP001,2025-01-01,1,1,1.00,1,extra", MalformedReason.WRONG_COLUMN_COUNT),
        (b"CMP001,2025-01-01,-1,0,1.00,1", MalformedReason.INVALID_INTEGER),
        (b"CMP001,2025-01-01,+1,0,1.00,1", MalformedReason.INVALID_INTEGER),
        (b"CMP001,2025-01-01,1 0,0,1.00,1", MalformedReason.INVALID_INTEGER),
        (b"CMP001,2025-01-01,1,x,1.00,1", MalformedReason.INVALID_INTEGER),
        (b"CMP001,2025-01-01,1,1,1.00,", MalformedReason.INVALID_INTEGER),
        (b"CMP001,2025-01-01,1,1,1.001,1", MalformedReason.INVALID_SPEND),
        (b"CMP001,2025-01-01,1,1, -1.00,1", MalformedReason.INVALID_SPEND),
        (b"CMP001,2025-01-01,1,1,1 .00,1", MalformedReason.INVALID_SPEND),
    ],
)
def test_record_parser_rejects_malformed(line: bytes, reason: MalformedReason) -> None:
    assert STANDARD_PARSER.parse(line) == reason


def test_record_parser_follows_layout() -> None:
    parser = RecordParser(ColumnLayout.from_columns(SHUFFLED_HEADER.split(",")))

    assert parser.parse(b"45.50,any text,CMP001,12,2025-01-01,300,12000") == (
        b"CMP001",
        12000,
        300,
        4550,
        12,
    )
    assert parser.parse(b"45.50,CMP001,12,2025-01-01,300,12000") == (
        MalformedReason.WRONG_COLUMN_COUNT
    )


@pytest.mark.parametrize("prefix", ["", "\N{BYTE ORDER MARK}"], ids=["plain", "bom"])
def test_read_header_returns_data_offset(write_csv: CsvWriter, prefix: str) -> None:
    path = write_csv(["CMP001,2025-01-01,10,1,1.00,1"], header=f"{prefix}{HEADER}")

    assert read_header(path).data_start == len(f"{prefix}{HEADER}\r\n".encode())
    assert _aggregate_whole(path).valid_rows == 1


@pytest.mark.parametrize(
    ("header", "positions", "width"),
    [
        (HEADER, (0, 1, 2, 3, 4, 5), 6),
        ("campaign_id,date,clicks,impressions,spend,conversions", (0, 1, 3, 2, 4, 5), 6),
        (SHUFFLED_HEADER, (2, 4, 6, 5, 0, 3), 7),
        (" campaign_id , date,impressions,clicks,spend,conversions", (0, 1, 2, 3, 4, 5), 6),
        (
            '"campaign_id","date","impressions","clicks","spend","conversions"',
            (0, 1, 2, 3, 4, 5),
            6,
        ),
    ],
    ids=["standard", "reordered", "reordered-with-extra", "padded-names", "quoted-names"],
)
def test_read_header_maps_columns_by_name(
    write_csv: CsvWriter, header: str, positions: tuple[int, ...], width: int
) -> None:
    assert read_header(write_csv([], header=header)).layout == ColumnLayout(positions, width)


@pytest.mark.parametrize(
    ("header", "message"),
    [
        ("campaign_id,date,impressions,spend", "missing required columns: clicks, conversions"),
        (f"{HEADER},spend", "duplicated required columns: spend"),
        (f"{HEADER},", "header ends with a comma, so its last column has no name"),
        (f'"{HEADER}', "header has invalid quoting"),
    ],
    ids=["missing-two", "duplicated", "trailing-comma", "invalid-quoting"],
)
def test_read_header_rejects_unusable_columns(
    write_csv: CsvWriter, header: str, message: str
) -> None:
    with pytest.raises(InputFormatError, match=message):
        read_header(write_csv([], header=header))


def test_read_header_stops_at_the_line_limit_when_there_is_no_line_break(tmp_path: Path) -> None:
    path = tmp_path / "no_newline.csv"
    path.write_bytes(HEADER.encode() + b"\r" + b"x" * MAX_LINE_BYTES)
    with pytest.raises(InputFormatError, match="no line break in the first 1,048,576 bytes"):
        read_header(path)


def test_read_header_rejects_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.csv"
    path.write_bytes(b"")
    with pytest.raises(InputFormatError, match="empty"):
        read_header(path)


@pytest.mark.parametrize("newline", ["\r\n", "\n"])
def test_aggregate_range_sums_valid_rows(write_csv: CsvWriter, newline: str) -> None:
    path = write_csv(
        [
            "CMP001,2025-01-01,12000,300,45.50,12",
            "CMP002,2025-01-01,8000,120,28.00,4",
            "CMP001,2025-01-02,14000,340,48.2,0",
        ],
        newline=newline,
    )
    result = _aggregate_whole(path)

    assert result.totals == {
        b"CMP001": CampaignTotals(26000, 640, 9370, 12),
        b"CMP002": CampaignTotals(8000, 120, 2800, 4),
    }
    assert (result.lines_read, result.valid_rows) == (3, 3)


def test_aggregate_range_follows_header_layout(write_csv: CsvWriter) -> None:
    path = write_csv(
        [
            "45.50,first,CMP001,12,2025-01-01,300,12000",
            "28.00,,CMP002,4,2025-01-01,120,8000",
            "48.2,last,CMP001,0,2025-01-02,340,14000",
            "1.00,CMP003,1,2025-01-01,1,10",
        ],
        header=SHUFFLED_HEADER,
    )
    result = _aggregate_whole(path)

    assert result.totals == {
        b"CMP001": CampaignTotals(26000, 640, 9370, 12),
        b"CMP002": CampaignTotals(8000, 120, 2800, 4),
    }
    assert result.malformed == {MalformedReason.WRONG_COLUMN_COUNT: 1}


def test_aggregate_range_counts_malformed_and_skips_blank_lines(write_csv: CsvWriter) -> None:
    path = write_csv(
        [
            "CMP001,2025-01-01,10,1,1.00,1",
            "",
            "CMP001,2025-01-01,ten,1,1.00,1",
            ",2025-01-01,10,1,1.00,1",
            "   ,2025-01-01,10,1,1.00,1",
            " \t ",
        ]
    )
    result = _aggregate_whole(path)

    assert (result.lines_read, result.valid_rows, result.blank_lines) == (6, 1, 2)
    assert result.malformed == {
        MalformedReason.INVALID_INTEGER: 1,
        MalformedReason.INVALID_CAMPAIGN_ID: 2,
    }
    assert [(s.line_number, s.reason) for s in result.samples] == [
        (3, MalformedReason.INVALID_INTEGER),
        (4, MalformedReason.INVALID_CAMPAIGN_ID),
        (5, MalformedReason.INVALID_CAMPAIGN_ID),
    ]
    assert list(result.totals) == [b"CMP001"]


@pytest.mark.parametrize("campaign_id", [b"CMP\xff", b'"CMP\xff"'], ids=["bare", "quoted"])
def test_aggregate_range_rejects_non_utf8_campaign_id(tmp_path: Path, campaign_id: bytes) -> None:
    path = tmp_path / "input.csv"
    path.write_bytes(f"{HEADER}\n".encode() + campaign_id + b",2025-01-01,10,1,1.00,1\n")
    result = _aggregate_whole(path)

    assert result.totals == {}
    assert result.malformed == {MalformedReason.INVALID_CAMPAIGN_ID: 1}


def test_aggregate_range_skips_overlong_lines_without_reading_them_whole(
    write_csv: CsvWriter,
) -> None:
    overlong = "CMP002,2025-01-01,1,1,1.00," + "9" * (3 * MAX_LINE_BYTES)
    path = write_csv(["CMP001,2025-01-01,10,1,1.00,1", overlong, "CMP001,2025-01-01,5,1,1.00,1"])
    result = _aggregate_whole(path)

    assert (result.lines_read, result.valid_rows) == (3, 2)
    assert result.malformed == {MalformedReason.LINE_TOO_LONG: 1}
    assert result.samples[0].line_number == 2
    assert result.totals == {b"CMP001": CampaignTotals(15, 2, 200, 2)}


@pytest.mark.parametrize("trailing_newline", [True, False])
def test_every_split_point_processes_each_line_once(tmp_path: Path, trailing_newline: bool) -> None:
    rows = [f"CMP00{i % 3},2025-01-0{i % 9 + 1},{100 + i},{i},{i}.5,{i % 4}" for i in range(12)]
    content = "\r\n".join([HEADER, *rows]) + ("\r\n" if trailing_newline else "")
    path = tmp_path / "input.csv"
    path.write_bytes(content.encode())

    _assert_every_split_matches_whole(path, expected_lines=len(rows))


def test_every_split_point_handles_overlong_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = ["A,d,1,1,1,1", "B,d,22,2,2.25,2" + " " * 40, "A,d,3,3,3,3", "C," * 30, "B,d,4,4,4,4"]
    path = tmp_path / "input.csv"
    path.write_bytes("\n".join([HEADER, *rows, ""]).encode())
    header = read_header(path)
    monkeypatch.setattr(reader, "MAX_LINE_BYTES", 24)

    whole = _assert_every_split_matches_whole(path, expected_lines=len(rows), header=header)
    assert whole.malformed == {MalformedReason.LINE_TOO_LONG: 2}


def _assert_every_split_matches_whole(
    path: Path, expected_lines: int, header: reader.CsvHeader | None = None
) -> RangeResult:
    header = header or read_header(path)
    start, end, layout = header.data_start, path.stat().st_size, header.layout
    whole = aggregate_range(path, start, end, layout)
    assert whole.lines_read == expected_lines
    for split in range(start, end + 1):
        first = aggregate_range(path, start, split, layout)
        second = aggregate_range(path, split, end, layout)
        assert first.lines_read + second.lines_read == expected_lines
        assert first.valid_rows + second.valid_rows == whole.valid_rows
        assert first.malformed + second.malformed == whole.malformed
        merged = {key: CampaignTotals() for key in whole.totals}
        for part in (first, second):
            for key, totals in part.totals.items():
                merged[key].merge(totals)
        assert merged == whole.totals
    return whole
