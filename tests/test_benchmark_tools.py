import os
import subprocess
import sys
import time

from scripts.benchmark import MemoryPeaks, RunResult, outputs_identical
from scripts.process_memory import ProcessMemory, default_probe, descendants, tree_memory

ALLOCATION_BYTES = 64 * 1024 * 1024
CHILD_CODE = f"import sys; block = b'x' * {ALLOCATION_BYTES}; sys.stdin.read()"
WAIT_SECONDS = 10


def test_descendants_follow_parent_links() -> None:
    parents = {1: 0, 10: 1, 11: 10, 12: 10, 20: 2, 0: 0}

    assert sorted(descendants(10, parents)) == [10, 11, 12]


def test_memory_peaks_track_tree_sum_and_largest_process_peak() -> None:
    peaks = MemoryPeaks()
    peaks.observe([ProcessMemory(1, 100, 150), ProcessMemory(2, 50, 400)])
    peaks.observe([ProcessMemory(1, 120, 160)])

    assert (peaks.tree_bytes, peaks.process_bytes) == (150, 400)


def test_outputs_identical_compares_digests() -> None:
    first, second = RunResult(1, 1, 1.0, 0, 0, "a"), RunResult(2, 1, 1.0, 0, 0, "a")

    assert outputs_identical([first, second])
    assert not outputs_identical([first, RunResult(2, 2, 1.0, 0, 0, "b")])


def test_tree_memory_sums_the_child_subtree() -> None:
    child = subprocess.Popen([sys.executable, "-c", CHILD_CODE], stdin=subprocess.PIPE)
    try:
        deadline = time.monotonic() + WAIT_SECONDS
        subtree = tree_memory(default_probe(), child.pid)
        while sum(m.rss_bytes for m in subtree) < ALLOCATION_BYTES and time.monotonic() < deadline:
            time.sleep(0.05)
            subtree = tree_memory(default_probe(), child.pid)
        whole_tree = tree_memory(default_probe(), os.getpid())

        assert subtree[0].pid == child.pid
        assert sum(memory.rss_bytes for memory in subtree) >= ALLOCATION_BYTES
        assert {memory.pid for memory in subtree} <= {memory.pid for memory in whole_tree}
    finally:
        assert child.stdin is not None
        child.stdin.close()
        child.wait(timeout=WAIT_SECONDS)
