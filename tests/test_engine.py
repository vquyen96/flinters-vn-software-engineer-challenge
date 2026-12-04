import pytest

from ad_aggregator import engine
from ad_aggregator.engine import aggregate_file, limit_workers, merge_results, plan_ranges
from ad_aggregator.models import CampaignTotals, MalformedReason, RangeResult
from tests.helpers import CsvWriter


@pytest.mark.parametrize(
    ("platform", "requested", "expected"),
    [("win32", 100, 61), ("win32", 61, 61), ("linux", 100, 100)],
)
def test_limit_workers_respects_the_windows_process_pool_cap(
    monkeypatch: pytest.MonkeyPatch, platform: str, requested: int, expected: int
) -> None:
    monkeypatch.setattr(engine.sys, "platform", platform)

    assert limit_workers(requested) == expected


def test_plan_ranges_covers_span_without_gaps() -> None:
    ranges = plan_ranges(10, 110, workers=3, min_range_bytes=1)

    assert ranges == [(10, 43), (43, 76), (76, 110)]


def test_plan_ranges_uses_one_range_for_small_input() -> None:
    assert plan_ranges(10, 110, workers=8, min_range_bytes=1000) == [(10, 110)]


def test_plan_ranges_is_empty_without_data() -> None:
    assert plan_ranges(50, 50, workers=4, min_range_bytes=1) == []


def test_merge_results_sums_totals_and_renumbers_samples() -> None:
    first = RangeResult(totals={b"A": CampaignTotals(10, 1, 100, 1)}, lines_read=3, valid_rows=2)
    first.malformed[MalformedReason.INVALID_SPEND] = 1
    second = RangeResult(
        totals={b" A\t": CampaignTotals(5, 2, 50, 0), b"B": CampaignTotals(1, 0, 0, 0)},
        lines_read=2,
        valid_rows=1,
        blank_lines=1,
    )
    second.record_malformed(MalformedReason.INVALID_INTEGER, b"bad")

    merged = merge_results([first, second])

    assert merged.campaigns == {"A": CampaignTotals(15, 3, 150, 1), "B": CampaignTotals(1)}
    assert (merged.lines_read, merged.valid_rows, merged.blank_lines) == (5, 3, 1)
    assert merged.malformed == {
        MalformedReason.INVALID_SPEND: 1,
        MalformedReason.INVALID_INTEGER: 1,
    }
    assert [sample.line_number for sample in merged.samples] == [6]


def test_parallel_and_sequential_results_match(write_csv: CsvWriter) -> None:
    rows = [
        f"CMP{i % 7:03d},2025-02-{i % 28 + 1:02d},{1000 + i},{i % 90},{i}.{i % 10},{i % 5}"
        for i in range(400)
    ]
    rows[123] = "CMP001,2025-02-01,1,1,oops,1"
    path = write_csv(rows)

    sequential = aggregate_file(path, workers=1)
    parallel = aggregate_file(path, workers=4, min_range_bytes=1)

    assert parallel == sequential
    assert sequential.valid_rows == 399
    assert [sample.line_number for sample in sequential.samples] == [125]
