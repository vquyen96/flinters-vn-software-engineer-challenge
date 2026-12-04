# Ad Performance Aggregator (FV-SEC001)

A command-line tool that reads a large advertising CSV (`ad_data.csv`, ~1 GB, 26.8 million
rows), aggregates it by `campaign_id` and writes two reports:

- `top10_ctr.csv`: the 10 campaigns with the highest CTR (`total_clicks / total_impressions`)
- `top10_cpa.csv`: the 10 campaigns with the lowest CPA (`total_spend / total_conversions`),
  excluding campaigns with zero conversions

The file is streamed, so memory does not grow with its size. It is split into byte ranges that
are processed in parallel. On a 6-core desktop the full file takes **15.0 s with 8 workers**
and **64.7 s with one**, with a peak of **~18 MiB per process**. The runtime uses only the
Python standard library.

The result files for `ad_data.csv` are committed in [`results/`](results/).

## Setup

Requires Python 3.11 or newer. Nothing needs installing to run the tool.

```bash
unzip ad_data.csv.zip                     # gives ad_data.csv (not committed)
python -m venv .venv                      # only needed for tests and linting
source .venv/bin/activate                 # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt       # pytest, ruff
```

## Running

```bash
python aggregator.py --input ad_data.csv --output results/
```

| Option | Default | Meaning |
|---|---|---|
| `--input` | required | CSV file to read |
| `--output` | required | directory for the two reports; created if missing |
| `--workers` | `os.cpu_count()` | worker processes; set it to the number of physical cores (see [Choosing `--workers`](#choosing---workers)) |

Progress and problems go to stderr, for example:

```text
INFO read 26843544 data lines: 26843544 valid, 0 malformed, 0 blank; 50 campaigns
INFO wrote results/top10_ctr.csv
INFO wrote results/top10_cpa.csv
INFO finished in 15.08s
```

Skipped rows are counted by reason, and the first five are logged with their line numbers.

| Exit code | When |
|---:|---|
| 0 | reports written |
| 1 | the input cannot be used (missing, empty, unusable header), no valid rows (nothing is written), output cannot be written, or a worker crashed |
| 2 | invalid command-line arguments |
| 130 | interrupted with Ctrl+C |

### Docker

The image uses `python:3.12-slim` and runs as a non-root user. Mount the folder that holds the
data and pass container paths:

```bash
docker build -t ad-aggregator .
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/work" ad-aggregator \
    --input /work/ad_data.csv --output /work/results
```

`--user` lets the container write `results/` as you on Linux. On Windows (PowerShell, Docker
Desktop) leave it out and use `-v "${PWD}:/work"`. If the container is given a CPU limit, also
pass `--workers`, because Python 3.12 counts the host's CPUs. With Docker Desktop on the
benchmark machine the full file took about 25 s, against 15 s natively, because reading a
bind-mounted Windows folder is slower.

### Tests and linting

```bash
python -m pytest        # 102 tests, about 1 s
ruff check . && ruff format --check .
```

The tests cover parsing and validation, every split point of a byte range, parallel results
matching sequential ones, ranking ties, rounding, the challenge's example tables and the CLI's
exit codes.

## Output format

Both files have the columns
`campaign_id,total_impressions,total_clicks,total_spend,total_conversions,CTR,CPA`.

- `total_spend` and `CPA` have 2 decimals, `CTR` has 4, all rounded half-up from the exact
  value.
- A campaign with zero total impressions has an empty CTR and is left out of the CTR ranking.
  A campaign with zero total conversions has an empty CPA and is left out of the CPA ranking.
- Ties on the exact ratio are broken by `campaign_id` ascending. With fewer than 10 rankable
  campaigns, a file has fewer rows.

## Results on `ad_data.csv`

Machine: Intel Core i5-10400 (6 physical / 12 logical cores), 15.9 GiB RAM, Windows 10, CPython 3.12.10.

Each configuration was run 3 times after one warm-up run, so the file was in the OS cache.
Time is wall clock for the whole command, including interpreter start-up. Memory is the peak
resident set size of the whole process tree (main process plus workers), sampled every 50 ms.
All 15 runs produced byte-identical reports. Full log:
[`benchmarks/benchmark-20261204-170952.md`](benchmarks/benchmark-20261204-170952.md).

| `--workers` | median time (s) | min–max (s) | speedup | peak memory, process tree (MiB) | peak memory, largest process (MiB) |
|---:|---:|---:|---:|---:|---:|
| 1 | 64.70 | 64.08–65.81 | 1.00× | 20.7 | 17.4 |
| 2 | 33.69 | 33.39–34.53 | 1.92× | 56.0 | 17.8 |
| 4 | 19.02 | 18.21–20.60 | 3.40× | 90.8 | 17.9 |
| 8 | **15.02** | 14.88–15.04 | 4.31× | 160.6 | 18.0 |
| 12 (default here) | 15.08 | 14.89–19.51 | 4.29× | 230.1 | 18.0 |

Reproduce with:

```bash
python -m scripts.benchmark --input ad_data.csv --workers 1 2 4 8 12 --repeat 3
```

### Choosing `--workers`

Speed scales well up to 4 workers and flattens at 8: the machine has 6 physical
cores, and hyper-threading adds little to CPU-bound Python. Each worker holds a fixed ~18 MiB,
so 12 workers cost about 70 MiB more than 8 for the same time. **Set `--workers` to the
number of physical cores.** The default stays `os.cpu_count()` (logical cores) because the
standard library cannot count physical cores portably; on this machine the default is only
memory-wasteful, not slower.

## Design decisions

**Streaming plus byte ranges.** The file is opened in binary mode and read line by line. Only
the running totals stay in memory: one entry per campaign, plus a few malformed-row samples.
Memory therefore grows with the number of campaigns, not with the file size. For parallelism,
the data section is cut into equal byte ranges, one per worker. A line belongs to the range
that contains its first byte: each worker seeks to `start - 1` and skips to the next line
break. That way every line is read exactly once, whatever the split points, and a test checks
every split point of a sample file. Workers return per-campaign totals that the main process
adds up. Each range is at least 16 MiB, so small inputs run in a single process.

**Spend as integer cents.** `spend` is parsed from its text into integer cents (`45.5` gives
4550) and never goes through `float`. The sums are exact: about 26.8 million additions reach
totals of ~396 million dollars, and a float sum accumulates rounding error that could
change the last cent.

**Exact ranking with `Fraction`.** CTR and CPA are compared as exact fractions of integer
totals, so the order cannot depend on floating-point rounding. Rounding happens only when a
value is written. With 50 campaigns the cost is negligible.

**Why not pandas or polars.** The task is a single group-by-sum over five columns. The
standard library does it in bounded memory with no dependency to install. pandas would need
chunked reading to keep memory bounded and would parse `spend` as a float. A dataframe library
could be faster, but the parallel standard-library version is fast enough and easier to check.

**Profile and why the hot loop was not optimized further.** Single process, first 3 million
lines, cumulative cost of each step (best of 3):

| Step (cumulative) | ns per line | Share |
|---|---:|---:|
| Read the line | 177 | 7% |
| + strip line ending, split on commas | 427 | 10% |
| + quote, column-count and digit checks | 988 | 23% |
| + convert numbers (`int`, `parse_cents`) | 1793 | 33% |
| + dictionary lookup and adding to the totals | 2455 | 27% |
| `aggregate_range` as shipped | 2436 | |

Reading the file is cheap. Most of the time goes to CPython's per-line work: function calls,
`int()` and small objects. A version that inlines the whole loop and matches each line with
one compiled regex (falling back to the normal parser for lines the regex rejects) gives the
same results and is about 7% faster. It was not adopted. It turns several small, separately
tested functions into one long loop. It also saves only about 1 s with 8 workers,
where adding processes is the lever that matters.

**Columns by name.** The header is parsed with the `csv` module, so quoted column names and a
UTF-8 BOM work. Required columns are found by name, in any order; extra columns are ignored.
A missing or duplicated required column, a trailing comma or invalid quoting stops the run
with a message that names the problem. `date` must be in the header but its values are not
read, because no output uses them.

## Row validation

Principle: **skip only rows that cannot be read unambiguously; never skip a row because a
value looks unusual, and never correct a number.** A skipped row is counted under one reason
and does not stop the run.

| Reason (`MalformedReason`) | A row is skipped when |
|---|---|
| `LINE_TOO_LONG` | the line has no line break within 1 MiB; the rest is skipped without being loaded |
| `INVALID_QUOTING` | the line contains `"` and is not valid CSV quoting |
| `WRONG_COLUMN_COUNT` | the number of fields differs from the header |
| `INVALID_CAMPAIGN_ID` | `campaign_id` is empty after trimming whitespace, or is not valid UTF-8 |
| `INVALID_INTEGER` | `impressions`, `clicks` or `conversions` is not a plain non-negative integer (`-1`, `+1`, `1.0`, `1_000`, empty) |
| `INVALID_SPEND` | `spend` is not a non-negative amount with at most 2 decimals (`-1`, `1.234`, `1e3`, `.5`, empty) |

What is accepted:
- Whitespace around any field is trimmed, so ` CMP001 ` and `CMP001` are the same campaign.
- Quoted fields are allowed.
- `date` can hold any value.
- `clicks > impressions` and zero values are accepted: they are unusual but unambiguous.
- Empty or whitespace-only lines are counted as blank, not as malformed.

The provided file has no malformed rows.

## Notes on the results

- **CTRs are nearly identical.** All ten campaigns in `top10_ctr.csv` show `0.0275`. Their
  exact CTRs range from 0.027521 down to 0.027497, and the order follows those exact values,
  not the rounded ones. Likewise CMP049 and CMP032 both show a CPA of `19.30` in
  `top10_cpa.csv`, and CMP049 (19.296901) ranks ahead of CMP032 (19.297588).
- **CPA of CMP023 in the challenge's example table.** That example (not real data) lists
  CMP023 with spend `31150.00` and 1557 conversions, and a CPA of `20.00`. The correct value
  is 31150.00 / 1557 = 20.0064, which rounds to **`20.01`**. The test that reproduces the
  example table expects `20.01`.

## Known limitations

| Limitation | Behaviour |
|---|---|
| Quoted fields that contain a line break | Not supported. Byte-range splitting needs every line break to end a record, so such a record is split in two. The first piece is skipped as `INVALID_QUOTING`, but the second can parse as a row of its own with a wrong `campaign_id` (for `"CMP\n002",...` it becomes `002"`). The schema has no free-text column. |
| `spend` with more than 2 decimals | The row is skipped as `INVALID_SPEND` rather than silently rounded. |
| Lines longer than 1 MiB | The row is skipped as `LINE_TOO_LONG`; a header longer than 1 MiB stops the run. This bounds memory on any input. |
| CSV injection | Campaign IDs are written as they are. A value starting with `=`, `+`, `-` or `@` could run as a formula if a report is opened in Excel. |

## Project layout

```text
aggregator.py            entry point: python aggregator.py --input ... --output ...
ad_aggregator/
  cli.py                 arguments, logging, exit codes
  engine.py              byte-range planning, process pool, merging results
  reader.py              header mapping, row parsing and validation, aggregating one range
  models.py              totals, malformed-row reasons and samples
  report.py              ranking, rounding, CSV output
scripts/                 benchmark and its helpers (timing, process-tree memory, machine info)
benchmarks/              benchmark logs
tests/                   pytest suite
results/                 reports for ad_data.csv
```

Built with Claude Code; the prompts are in [`PROMPTS.md`](PROMPTS.md).
