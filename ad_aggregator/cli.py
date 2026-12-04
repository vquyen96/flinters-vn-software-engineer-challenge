"""Command-line interface: parse arguments, run the aggregation, map failures to exit codes."""

import argparse
import logging
import os
import sys
import time
from collections.abc import Sequence
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

from ad_aggregator.engine import aggregate_file
from ad_aggregator.models import AggregationResult
from ad_aggregator.reader import InputFormatError
from ad_aggregator.report import write_reports

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_INTERRUPTED = 130

logger = logging.getLogger("ad_aggregator")


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stderr)
    try:
        return run(args.input, args.output, args.workers)
    except (InputFormatError, OSError) as error:
        logger.error("%s", error)
        return EXIT_FAILURE
    except (BrokenProcessPool, MemoryError) as error:
        logger.error("aggregation aborted: %s", type(error).__name__)
        return EXIT_FAILURE
    except KeyboardInterrupt:
        logger.error("interrupted")
        return EXIT_INTERRUPTED


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Aggregate ad performance CSV by campaign_id and rank by CTR and CPA."
    )
    parser.add_argument("--input", type=Path, required=True, help="path to the input CSV file")
    parser.add_argument("--output", type=Path, required=True, help="directory for result CSVs")
    parser.add_argument(
        "--workers",
        type=_positive_int,
        default=os.cpu_count() or 1,
        help="number of worker processes (default: CPU count)",
    )
    return parser.parse_args(argv)


def run(input_path: Path, output_dir: Path, workers: int) -> int:
    if not input_path.is_file():
        logger.error("input file not found: %s", input_path)
        return EXIT_FAILURE
    started = time.perf_counter()
    result = aggregate_file(input_path, workers)
    log_summary(result)
    if not result.campaigns:
        logger.error("no valid rows in %s; no report written", input_path)
        return EXIT_FAILURE
    for path in write_reports(output_dir, result.campaigns):
        logger.info("wrote %s", path)
    logger.info("finished in %.2fs", time.perf_counter() - started)
    return EXIT_OK


def log_summary(result: AggregationResult) -> None:
    logger.info(
        "read %d data lines: %d valid, %d malformed, %d blank; %d campaigns",
        result.lines_read,
        result.valid_rows,
        result.malformed.total(),
        result.blank_lines,
        len(result.campaigns),
    )
    for reason, count in result.malformed.most_common():
        logger.warning("skipped %d rows: %s", count, reason)
    for sample in result.samples:
        logger.warning("line %d (%s): %r", sample.line_number, sample.reason, sample.text)


def _positive_int(value: str) -> int:
    if not value.isdigit() or int(value) < 1:
        raise argparse.ArgumentTypeError(f"must be a positive integer, got {value!r}")
    return int(value)
