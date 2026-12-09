# Benchmark methodology

The full profile uses ABBA followed by BAAB, where A is the baseline and B has the workload's experiment index. Each block starts with four warm-up SELECTs and then times ten SELECTs, for 40 observations per variant per workload. The smoke profile uses ABBA, two warm-ups and two measured calls per block. Fixing run order and balancing block positions reduces drift from measuring all baseline calls first. Index builds and statistics refresh can still warm pages unevenly. No OS or database buffers are flushed.

Timing uses `time.perf_counter_ns()` around an ordinary SELECT, complete result retrieval and Python row decoding over loopback. Queries use one persistent reader connection with concurrency one. Equivalence checks are outside the timer. SQL NULL is encoded as JSON null, and PostgreSQL text values remain strings. The fixture uses integer amounts and a fixed ISO timestamp representation. Unordered results compare sorted canonical row encodings with duplicates kept. Pagination compares rows in order. A changed result stops the experiment.

Nearest rank selects sorted observation `ceil(p*n)` for p50 and p95. The report stores all observations in nanoseconds and labels failed and unattempted samples. It suppresses ratios at the timer's reported resolution. EXPLAIN captures representative profiled execution and separately reports planning and execution times. Planner cost is a unitless relative estimate. The two measured time series cover different operations. The tool makes no guarantees about production performance, disk I/O, throughput, memory use, cold cache or write overhead.

## Historical native Windows full run

Run `f6f558b8f99543e7a38c4ef5b7021b3f`, 2026-12-09 16:55 UTC. Windows 11 build 26300, AMD64, Intel Core i5-13500H with 16 logical CPUs, CPython 3.13.18, PostgreSQL and libpq 18.7. The synthetic fixture used scale 1 and seed 28121. All 240 measured queries returned equivalent results across baseline and indexed variants. No timed queries failed or were dropped.

This single-workstation run predates the public release. The retained report, samples and six plans preserve the observed values. The public CI smoke profile verifies the experiment procedure, fixture identity and result equivalence using four measured calls per variant per workload. Its sample size and runner environment differ from the historical benchmark.

| Workload | Observed baseline → indexed plan | p50 before → after (ms) | p95 before → after (ms) | Index bytes |
| --- | --- | ---: | ---: | ---: |
| `order-lookup` | Sequential scan → index scan | 9.5703 → 0.2858 | 10.4696 → 0.3301 | 3,162,112 |
| `segment-orders` | Hash join with sequential scans → nested loop with bitmap index and heap scans | 9.3096 → 0.7086 | 9.8724 → 0.8282 | 3,219,456 |
| `recent-orders` | Sequential scan + sort → index scan with limit | 8.6595 → 0.6302 | 9.5104 → 0.8235 | 4,079,616 |

The point lookup and pagination avoid examining all 100,000 rows. The join uses selective index probes for the 20 specialty accounts. PostgreSQL still reads order heap pages in this indexed join. The EXPLAIN JSON and report identify the chosen nodes and show the actual and estimated row counts. The index sizes quantify storage cost. These measurements do not quantify write amplification or imply the same gain at other selectivities or hardware.

Reproduce the procedure using [the commands](REPRODUCTION.md). The retained inputs and outputs include [the raw samples](benchmark-evidence/windows-18.7/samples.csv), [the run JSON](benchmark-evidence/windows-18.7/benchmark.json), [the rendered report](benchmark-evidence/windows-18.7/REPORT.md) and [the SHA-256 manifest](benchmark-evidence/windows-18.7/SHA256SUMS.txt).
