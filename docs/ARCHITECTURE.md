# Architecture

The Python 3.13 CLI has two execution paths. `analyze` reads one local EXPLAIN JSON document, validates it and renders a redacted tree or normalized JSON without starting a server. Live commands provision and own a new native PostgreSQL 18 instance. The query catalog binds fixed parameters through `libpq`, and the benchmark engine measures the normal SELECT path separately from EXPLAIN capture.

| Component | Responsibility |
| --- | --- |
| `optimizer_lab/__main__.py` | CLI choices, native and offline execution paths, exit codes |
| `optimizer_lab/database.py` | Temporary cluster, authentication, separate roles, bounds and native `libpq` connection lifecycle |
| `optimizer_lab/workloads.py`, `optimizer_lab/sql/` | Reviewed queries and indexes, synthetic fixture creation and verification |
| `optimizer_lab/plan.py` | Bounded JSON parser, normalized tree, diagnostics and structure comparison |
| `optimizer_lab/benchmark.py` | Balanced blocks, result equivalence, percentiles and report serialization |

The native client boundary reuses the PostgreSQL client library and allows measured calls on a persistent reader connection. The trade-off is a platform-specific `libpq` loader and explicit native ownership and error handling. The cluster uses a separate owner connection for DDL and statistics preparation. Temporary files, sockets and subprocesses are scoped to a started command. The source distribution uses a normalized ZIP, with native software installed separately by the operator. [Runtime and isolation ADR](adr/001-runtime-and-isolation.md) · [Threat model](SECURITY.md)
