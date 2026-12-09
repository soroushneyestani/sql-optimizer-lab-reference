# SQL Query Optimizer Lab

Measure how PostgreSQL indexes change query plans and latency on an identical synthetic dataset. The CLI starts an isolated PostgreSQL instance, runs three reviewed workloads and checks that every timed result matches the reference result. It exports PostgreSQL's original JSON plans, a structured comparison, raw latency samples and a Markdown report.

PgHero provides a PostgreSQL performance dashboard. This lab runs self-contained index experiments and interprets local EXPLAIN JSON files. [PgHero](https://github.com/ankane/pghero)

## Quickstart

Install Python 3.13. Extract the release source ZIP, then install it in a fresh virtual environment. For live commands, install the native PostgreSQL 18 server utilities and client library. The verification workflow pins PostgreSQL 18.7. Use a regular user account, a writable temporary directory and local loopback access. Run these examples with the virtual environment active and the source directory as the working directory. The [installation and reproduction guide](docs/REPRODUCTION.md) also shows how to invoke the Windows launcher directly.

```console
sql-optimizer-lab --help
sql-optimizer-lab workloads
sql-optimizer-lab analyze --plan tests/plans/nested-parallel.json
sql-optimizer-lab doctor
sql-optimizer-lab fixtures verify
sql-optimizer-lab explain --workload order-lookup --variant optimized --analyze
sql-optimizer-lab benchmark --profile full --output benchmark-run
```

`benchmark-run` must be a new directory. It contains `benchmark.json`, `samples.csv`, `REPORT.md` and the raw plan JSON for every completed variant. The full profile records 40 latency samples per variant per workload. The CI smoke profile records four. An unsuccessful command returns exit status 1. Invalid arguments return 2. A handled keyboard interruption returns 130.

Live commands use only the lab's own disposable cluster. **`EXPLAIN ANALYZE` executes the query.** `explain` adds `ANALYZE` when `--analyze` is selected, using a fixed catalog of synthetic queries. Offline `analyze` parses a local JSON file. Raw plans can disclose schema names and values, so use synthetic or explicitly shareable plans for public examples. The supported measurements are warmed, single-client latency on synthetic data. Planner costs, EXPLAIN execution times and client-observed SELECT latency are separate quantities. Extra indexes consume storage and add write maintenance.

See the [documentation index](docs/README.md), [security boundaries](docs/SECURITY.md) and [verification guide](docs/TESTING.md). The source and synthetic fixtures are [MIT licensed](LICENSE).
