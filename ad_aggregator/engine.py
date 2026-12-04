"""Split the file into byte ranges, aggregate them in parallel and merge the results."""

from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from itertools import pairwise, repeat
from pathlib import Path

from ad_aggregator.models import (
    MAX_MALFORMED_SAMPLES,
    AggregationResult,
    CampaignTotals,
    RangeResult,
)
from ad_aggregator.reader import ColumnLayout, aggregate_range, read_header

ByteRange = tuple[int, int]

DEFAULT_MIN_RANGE_BYTES = 16 * 1024 * 1024
HEADER_LINES = 1


def aggregate_file(
    path: Path, workers: int, min_range_bytes: int = DEFAULT_MIN_RANGE_BYTES
) -> AggregationResult:
    """Aggregate a whole CSV file, using up to `workers` processes."""
    header = read_header(path)
    ranges = plan_ranges(header.data_start, path.stat().st_size, workers, min_range_bytes)
    return merge_results(_run_ranges(path, ranges, header.layout))


def plan_ranges(start: int, end: int, workers: int, min_range_bytes: int) -> list[ByteRange]:
    """Cut [start, end) into equal byte ranges; workers re-align them to line starts."""
    size = end - start
    if size <= 0:
        return []
    count = max(1, min(workers, size // min_range_bytes))
    bounds = [start + size * index // count for index in range(count + 1)]
    return list(pairwise(bounds))


def merge_results(results: Iterable[RangeResult]) -> AggregationResult:
    """Combine range results given in file order."""
    merged = AggregationResult()
    for result in results:
        _merge_samples(merged, result, HEADER_LINES + merged.lines_read)
        _merge_totals(merged.campaigns, result.totals)
        merged.lines_read += result.lines_read
        merged.valid_rows += result.valid_rows
        merged.malformed.update(result.malformed)
    return merged


def _run_ranges(path: Path, ranges: list[ByteRange], layout: ColumnLayout) -> list[RangeResult]:
    if len(ranges) <= 1:
        return [aggregate_range(path, start, end, layout) for start, end in ranges]
    starts = [start for start, _ in ranges]
    ends = [end for _, end in ranges]
    with ProcessPoolExecutor(max_workers=len(ranges)) as pool:
        return list(pool.map(aggregate_range, repeat(path), starts, ends, repeat(layout)))


def _merge_totals(target: dict[str, CampaignTotals], source: dict[bytes, CampaignTotals]) -> None:
    """Merge raw-keyed totals; ids differing only by surrounding whitespace are one campaign."""
    for raw_id, totals in source.items():
        campaign_id = raw_id.strip().decode("utf-8")
        target.setdefault(campaign_id, CampaignTotals()).merge(totals)


def _merge_samples(merged: AggregationResult, result: RangeResult, lines_before: int) -> None:
    room = MAX_MALFORMED_SAMPLES - len(merged.samples)
    merged.samples.extend(
        replace(sample, line_number=lines_before + sample.line_number)
        for sample in result.samples[:room]
    )
