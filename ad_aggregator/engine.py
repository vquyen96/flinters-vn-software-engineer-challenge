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
    ChunkResult,
)
from ad_aggregator.reader import ColumnLayout, aggregate_range, read_header

ByteRange = tuple[int, int]

DEFAULT_MIN_CHUNK_BYTES = 16 * 1024 * 1024
HEADER_LINES = 1


def aggregate_file(
    path: Path, workers: int, min_chunk_bytes: int = DEFAULT_MIN_CHUNK_BYTES
) -> AggregationResult:
    """Aggregate a whole CSV file, using up to `workers` processes."""
    header = read_header(path)
    ranges = plan_ranges(header.data_start, path.stat().st_size, workers, min_chunk_bytes)
    return merge_results(_run_ranges(path, ranges, header.layout))


def plan_ranges(start: int, end: int, workers: int, min_chunk_bytes: int) -> list[ByteRange]:
    """Cut [start, end) into equal byte ranges; workers re-align them to line starts."""
    size = end - start
    if size <= 0:
        return []
    count = max(1, min(workers, size // min_chunk_bytes))
    bounds = [start + size * index // count for index in range(count + 1)]
    return list(pairwise(bounds))


def merge_results(chunks: Iterable[ChunkResult]) -> AggregationResult:
    """Combine chunk results given in file order."""
    merged = AggregationResult()
    for chunk in chunks:
        _merge_samples(merged, chunk, HEADER_LINES + merged.line_count)
        _merge_totals(merged.campaigns, chunk.totals)
        merged.line_count += chunk.line_count
        merged.valid_rows += chunk.valid_rows
        merged.malformed.update(chunk.malformed)
    return merged


def _run_ranges(path: Path, ranges: list[ByteRange], layout: ColumnLayout) -> list[ChunkResult]:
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


def _merge_samples(merged: AggregationResult, chunk: ChunkResult, lines_before: int) -> None:
    room = MAX_MALFORMED_SAMPLES - len(merged.samples)
    merged.samples.extend(
        replace(sample, line_number=lines_before + sample.line_number)
        for sample in chunk.samples[:room]
    )
