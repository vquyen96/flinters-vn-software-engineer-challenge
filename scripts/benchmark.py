"""Time the aggregator CLI and sample the peak memory of its whole process tree.

Run from the repository root:
    python -m scripts.benchmark --input ad_data.csv --workers 1 2 4 8 12 --repeat 3

Each run executes `python aggregator.py` as a child process. Wall time is measured around
the child (interpreter start-up included). Memory is sampled every --interval seconds:
"peak tree RSS" is the largest observed sum of resident memory over the child and all of
its descendants; "max process peak" is the largest per-process peak the OS reports.
A Markdown log with machine details is written to --log-dir.
"""

import argparse
import hashlib
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from scripts.machine_info import machine_info
from scripts.process_memory import MemoryProbe, ProcessMemory, default_probe, tree_memory

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENTRY_POINT = PROJECT_ROOT / "aggregator.py"
REPORT_FILES = ("top10_ctr.csv", "top10_cpa.csv")
MIB = 1024**2


@dataclass(frozen=True, slots=True)
class RunResult:
    workers: int
    run: int
    seconds: float
    peak_tree_bytes: int
    peak_process_bytes: int
    output_digest: str


@dataclass(slots=True)
class MemoryPeaks:
    tree_bytes: int = 0
    process_bytes: int = 0

    def observe(self, processes: list[ProcessMemory]) -> None:
        self.tree_bytes = max(self.tree_bytes, sum(p.rss_bytes for p in processes))
        self.process_bytes = max([self.process_bytes, *(p.peak_rss_bytes for p in processes)])


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    probe = default_probe()
    for _ in range(args.warmup):
        measure(args.input, max(args.workers), 0, probe, args.interval)
    results = []
    for workers in args.workers:
        for run in range(1, args.repeat + 1):
            result = measure(args.input, workers, run, probe, args.interval)
            print(format_run(result), flush=True)
            results.append(result)
    log_path = write_log(args, results)
    print(f"log written to {log_path}")
    return 0 if outputs_identical(results) else 1


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4, 8, 12])
    parser.add_argument("--repeat", type=int, default=3, help="runs per worker count")
    parser.add_argument("--warmup", type=int, default=1, help="unrecorded runs to warm caches")
    parser.add_argument("--interval", type=float, default=0.05, help="memory sampling period")
    parser.add_argument("--log-dir", type=Path, default=PROJECT_ROOT / "benchmarks")
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    return args


def measure(
    input_path: Path, workers: int, run: int, probe: MemoryProbe, interval: float
) -> RunResult:
    """Run the CLI once into a temporary directory and record time, memory and output."""
    with tempfile.TemporaryDirectory() as output:
        output_dir = Path(output)
        command = [sys.executable, str(ENTRY_POINT), "--input", str(input_path)]
        command += ["--output", str(output_dir / "results"), "--workers", str(workers)]
        peaks = MemoryPeaks()
        stop = threading.Event()
        with (output_dir / "stderr.log").open("w") as stderr:
            started = time.perf_counter()
            process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=stderr)
            sampler = threading.Thread(
                target=_sample_until, args=(stop, probe, process.pid, peaks, interval)
            )
            sampler.start()
            exit_code = process.wait()
            seconds = time.perf_counter() - started
            stop.set()
            sampler.join()
        if exit_code != 0:
            log = (output_dir / "stderr.log").read_text()
            raise RuntimeError(f"aggregator exited with {exit_code}:\n{log}")
        digest = digest_outputs(output_dir / "results")
    return RunResult(workers, run, seconds, peaks.tree_bytes, peaks.process_bytes, digest)


def _sample_until(
    stop: threading.Event, probe: MemoryProbe, pid: int, peaks: MemoryPeaks, interval: float
) -> None:
    while not stop.is_set():
        peaks.observe(tree_memory(probe, pid))
        stop.wait(interval)


def digest_outputs(results_dir: Path) -> str:
    digest = hashlib.sha256()
    for name in REPORT_FILES:
        digest.update((results_dir / name).read_bytes())
    return digest.hexdigest()


def outputs_identical(results: list[RunResult]) -> bool:
    return len({result.output_digest for result in results}) == 1


def format_run(result: RunResult) -> str:
    return (
        f"workers={result.workers:<3} run={result.run} {result.seconds:7.2f}s  "
        f"peak tree RSS {result.peak_tree_bytes / MIB:7.1f} MiB  "
        f"max process peak {result.peak_process_bytes / MIB:6.1f} MiB"
    )


def write_log(args: argparse.Namespace, results: list[RunResult]) -> Path:
    args.log_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone()
    path = args.log_dir / f"benchmark-{now:%Y%m%d-%H%M%S}.md"
    path.write_text(render_log(args, results, now), encoding="utf-8")
    return path


def render_log(args: argparse.Namespace, results: list[RunResult], now: datetime) -> str:
    sections = [
        f"# Benchmark {now:%Y-%m-%d %H:%M %z}",
        _setup_section(args),
        _machine_section(),
        summary_section(results),
        _runs_section(results),
    ]
    return "\n\n".join(sections) + "\n"


def _setup_section(args: argparse.Namespace) -> str:
    size = args.input.stat().st_size
    return "\n".join(
        [
            "## Setup",
            "",
            "- Command: `python aggregator.py --input <input> --output <tmp> --workers <N>`",
            f"- Input: `{args.input.name}` ({size:,} bytes)",
            f"- Runs per worker count: {args.repeat}, unrecorded warm-up runs: {args.warmup}",
            f"- Memory sampling interval: {args.interval * 1000:.0f} ms",
            "- Time is wall-clock for the whole command, interpreter start-up included.",
            "- On Windows a venv's python.exe is a launcher that runs the real interpreter as "
            "its child; the launcher's few MiB are included in peak tree RSS.",
        ]
    )


def _machine_section() -> str:
    rows = [f"| {key} | {value} |" for key, value in machine_info().items()]
    return "\n".join(["## Machine", "", "| | |", "|---|---|", *rows])


def summary_section(results: list[RunResult]) -> str:
    by_workers: dict[int, list[RunResult]] = {}
    for result in results:
        by_workers.setdefault(result.workers, []).append(result)
    single = by_workers.get(1)
    baseline = statistics.median(r.seconds for r in single) if single else None
    lines = [
        "## Summary",
        "",
        "| workers | min s | median s | max s | speedup vs 1 worker "
        "| median peak tree RSS MiB | max process peak MiB |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for workers, runs in by_workers.items():
        seconds = [r.seconds for r in runs]
        median = statistics.median(seconds)
        tree = statistics.median(r.peak_tree_bytes for r in runs) / MIB
        process = max(r.peak_process_bytes for r in runs) / MIB
        speedup = f"{baseline / median:.2f}x" if baseline else "n/a"
        lines.append(
            f"| {workers} | {min(seconds):.2f} | {median:.2f} | {max(seconds):.2f} "
            f"| {speedup} | {tree:.1f} | {process:.1f} |"
        )
    identical = "yes" if outputs_identical(results) else "**NO**"
    lines += ["", f"Output files identical across all runs: {identical}."]
    return "\n".join(lines)


def _runs_section(results: list[RunResult]) -> str:
    lines = [
        "## Runs",
        "",
        "| workers | run | seconds | peak tree RSS MiB | max process peak MiB |",
        "|---:|---:|---:|---:|---:|",
    ]
    lines += [
        f"| {r.workers} | {r.run} | {r.seconds:.2f} | {r.peak_tree_bytes / MIB:.1f} "
        f"| {r.peak_process_bytes / MIB:.1f} |"
        for r in results
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
