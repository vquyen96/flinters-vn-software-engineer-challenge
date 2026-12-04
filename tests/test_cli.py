import logging
import subprocess
import sys
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import pytest

from ad_aggregator import cli
from ad_aggregator.cli import EXIT_FAILURE, EXIT_OK, main
from ad_aggregator.models import MalformedReason
from tests.helpers import CsvWriter

PROJECT_ROOT = Path(__file__).resolve().parent.parent

SAMPLE_ROWS = [
    "CMP001,2025-01-01,12000,300,45.50,12",
    "CMP002,2025-01-01,8000,120,28.00,4",
    "CMP001,2025-01-02,14000,340,48.20,15",
    "CMP003,2025-01-01,5000,60,15.00,3",
    "CMP002,2025-01-02,8500,150,31.00,5",
]
HEADER_OUT = "campaign_id,total_impressions,total_clicks,total_spend,total_conversions,CTR,CPA\n"


def test_main_writes_expected_reports(write_csv: CsvWriter, tmp_path: Path) -> None:
    output = tmp_path / "results"

    exit_code = main(["--input", str(write_csv(SAMPLE_ROWS)), "--output", str(output)])

    assert exit_code == EXIT_OK
    assert (output / "top10_ctr.csv").read_text() == (
        HEADER_OUT
        + "CMP001,26000,640,93.70,27,0.0246,3.47\n"
        + "CMP002,16500,270,59.00,9,0.0164,6.56\n"
        + "CMP003,5000,60,15.00,3,0.0120,5.00\n"
    )
    assert (output / "top10_cpa.csv").read_text() == (
        HEADER_OUT
        + "CMP001,26000,640,93.70,27,0.0246,3.47\n"
        + "CMP003,5000,60,15.00,3,0.0120,5.00\n"
        + "CMP002,16500,270,59.00,9,0.0164,6.56\n"
    )


def test_main_logs_malformed_rows_and_continues(
    write_csv: CsvWriter, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = write_csv([*SAMPLE_ROWS, "CMP004,2025-01-01,abc,1,1.00,1"])

    exit_code = main(["--input", str(path), "--output", str(tmp_path / "out")])

    assert exit_code == EXIT_OK
    assert f"skipped 1 rows: {MalformedReason.INVALID_INTEGER}" in caplog.text
    assert "line 7" in caplog.text


def test_main_treats_whitespace_only_lines_as_blank(
    write_csv: CsvWriter, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    path = write_csv([*SAMPLE_ROWS, "", "   ", "\t"])

    assert main(["--input", str(path), "--output", str(tmp_path / "out")]) == EXIT_OK
    assert "read 8 data lines: 5 valid, 0 malformed, 3 blank; 3 campaigns" in caplog.text


def test_main_merges_campaign_ids_differing_only_by_quotes_or_whitespace(
    write_csv: CsvWriter, tmp_path: Path
) -> None:
    rows = [*SAMPLE_ROWS, '" CMP003",not-a-date,1000,10,5.00,1', "CMP003 ,,1000,10, 5.00 ,1"]
    output = tmp_path / "out"

    assert main(["--input", str(write_csv(rows)), "--output", str(output)]) == EXIT_OK
    report = (output / "top10_cpa.csv").read_text().splitlines()
    assert [line for line in report if "CMP003" in line] == ["CMP003,7000,80,25.00,5,0.0114,5.00"]


def test_main_fails_on_missing_input(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    exit_code = main(["--input", str(tmp_path / "nope.csv"), "--output", str(tmp_path / "out")])

    assert exit_code == EXIT_FAILURE
    assert "input file not found" in caplog.text


def test_main_fails_on_wrong_header(
    write_csv: CsvWriter, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = write_csv(SAMPLE_ROWS, header="id,date,impressions,clicks,spend,conversions")

    assert main(["--input", str(path), "--output", str(tmp_path / "out")]) == EXIT_FAILURE
    assert "missing required columns: campaign_id" in caplog.text


@pytest.mark.parametrize(
    "rows",
    [[], ["garbage", "CMP001,2025-01-01,-1,0,1.00,1"]],
    ids=["header-only", "all-malformed"],
)
def test_main_fails_without_valid_rows_and_writes_nothing(
    write_csv: CsvWriter, tmp_path: Path, rows: list[str]
) -> None:
    output = tmp_path / "out"
    path = write_csv(rows)

    assert main(["--input", str(path), "--output", str(output)]) == EXIT_FAILURE
    assert not output.exists()


@pytest.mark.parametrize("error", [BrokenProcessPool("worker died"), MemoryError()])
def test_main_reports_aborted_aggregation_without_traceback(
    write_csv: CsvWriter,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    def fail(*_: object) -> None:
        raise error

    monkeypatch.setattr(cli, "aggregate_file", fail)

    assert main(["--input", str(write_csv(SAMPLE_ROWS)), "--output", str(tmp_path)]) == EXIT_FAILURE
    assert f"aggregation aborted: {type(error).__name__}" in caplog.text


@pytest.mark.parametrize("workers", ["0", "-3", "abc"])
def test_main_rejects_non_positive_workers(
    write_csv: CsvWriter, tmp_path: Path, capsys: pytest.CaptureFixture[str], workers: str
) -> None:
    arguments = ["--input", str(write_csv(SAMPLE_ROWS)), "--output", str(tmp_path)]
    with pytest.raises(SystemExit) as exit_info:
        main([*arguments, "--workers", workers])

    assert exit_info.value.code == 2
    assert f"must be a positive integer, got '{workers}'" in capsys.readouterr().err


def test_script_entry_point_runs(write_csv: CsvWriter, tmp_path: Path) -> None:
    output = tmp_path / "results"
    completed = subprocess.run(
        [
            sys.executable,
            "aggregator.py",
            "--input",
            str(write_csv(SAMPLE_ROWS)),
            "--output",
            str(output),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == EXIT_OK, completed.stderr
    assert (output / "top10_ctr.csv").exists()
