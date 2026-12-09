# Reading and comparing PostgreSQL execution plans

## Capture

The live adapter submits a reviewed, parameterized `SELECT` to the lab's own PostgreSQL 18 instance. The read-only account captures `EXPLAIN (VERBOSE, SETTINGS, FORMAT JSON)` for estimates. With `--analyze`, and during benchmarks, the adapter adds `ANALYZE, BUFFERS`. The server executes the statement for `ANALYZE`, instruments the plan and returns the plan instead of query rows. The benchmark measures separate normal `SELECT` calls that retrieve every row. [PostgreSQL 18 EXPLAIN reference](https://www.postgresql.org/docs/18/sql-explain.html)

```console
sql-optimizer-lab explain --workload order-lookup --variant baseline --analyze
sql-optimizer-lab explain --workload order-lookup --variant optimized --analyze
sql-optimizer-lab analyze --plan tests/plans/nested-parallel.json --format json
```

For live experiments, the source of truth is the unmodified UTF-8 plan returned by PostgreSQL. A benchmark saves one raw plan from the first block of each variant. JSON reports keep the normalized tree, raw plan filename and its SHA-256. The CLI's offline input is a single-statement PostgreSQL JSON array. The bundled offline fixture is synthetic and exercises branches and optional fields that the live workloads may leave unused.

## Units and hierarchy

| Field | Interpretation |
| --- | --- |
| `Startup Cost`, `Total Cost` | Unitless planner estimates to start delivering rows and run the node to completion. The reported cost of an upper node includes input nodes. |
| `Plan Rows` | Estimated output rows per execution of the node. |
| `Actual Rows`, `Actual Startup Time`, `Actual Total Time` | Observed averages per loop. Times use milliseconds. An `Actual Loops` value of zero indicates the node was never executed. |
| `Planning Time`, `Execution Time` | Statement-level milliseconds reported by PostgreSQL. Timing for profiled execution excludes network transmission of the normal query results. |
| `Shared`, `Local`, `Temp` block counters | Buffer activity inclusive of child nodes. Root counters summarize executor activity. Planning counters appear separately. |

The analyzer shows the original hierarchy, branch roles, scan and join types, index names, aggregation strategy and parallel worker information when present. Optional metrics remain absent or `null` in the analysis, including a comparison delta when its baseline or optimized operand is unavailable. The raw plan also preserves attributes the analyzer does not interpret. [PostgreSQL 18 guide to using EXPLAIN](https://www.postgresql.org/docs/18/using-explain.html)

Use the per-loop estimate and actual together for cardinality analysis. The engine's rounded per-loop values multiplied by loops give approximate cumulative rows for a node. Worker work may overlap, and node timing already includes descendants. Adding node timings or inclusive buffers cannot establish overall execution time or I/O. A shared buffer read also does not establish a physical disk read because the operating system may cache the underlying file pages. [PostgreSQL 18 EXPLAIN reference](https://www.postgresql.org/docs/18/sql-explain.html)

## Comparisons and diagnostics

The structural comparison uses recursive operator identities and PostgreSQL parent roles, with sibling branches treated as multisets. A change from an `Outer` to an `Inner` branch remains visible. Reordering equivalent same-role branches in the JSON does not introduce a false change. The comparison lists added and removed operator instances and parent-child edges. The normalized tree retains received sibling order for inspection. Review the exact SQL and sort keys in the raw plan when investigating order-sensitive behavior.

`observed_indexes` lists names reported by plan nodes. `executed_index_nodes` narrows that list to names on nodes with a positive reported loop count. Index creation and size are independently checked in the catalogs. An index can be present without being selected by the planner. Compare the planned operator with sampled latency and verified result equivalence before drawing a conclusion.

| Diagnostic | Evidence threshold |
| --- | --- |
| `cardinality_gap` | A difference of at least ten rows per loop with an actual-to-estimated ratio of 0.1 or lower, 10 or higher, or undefined because the estimate is zero. When both counts are zero, there is no gap. |
| `selective_sequential_scan` | In a `Seq Scan`, at least 10,000 rows per loop are accounted for by reported output and filtered rows, with at least 90% filtered. |
| `sort_spill` | PostgreSQL reports `Disk` as sort space for the node or an individual worker. |
| `repeated_inner_scan` | The `Inner` branch of a `Nested Loop` reports at least 1,000 loops. |
| `temp_io` | Root-only temporary block read and write counts add to at least 256. |

The diagnostics guide inspection. A cardinality gap may reflect short-circuiting or a parent `LIMIT`. Sequential scans are often appropriate for a small table or a large fraction of a table. Cardinality advice is skipped for unexecuted nodes and the `BitmapAnd` and `BitmapOr` control nodes, whose row counts do not represent emitted tuples. A sort can use temporary space without exposing the particular sort-space field this analyzer inspects.

## Handling untrusted plans

Offline parsing imposes a 4 MiB byte limit, a JSON nesting limit of 96 and a maximum of 4,096 plan nodes. It validates known metric types, rejects duplicate object keys and non-finite numbers, and accepts unknown plan node types. Unusually precise imported numbers can appear as decimal strings in normalized JSON, preserving their value through serialization. Normalization lists condition names and counts sort and group expressions without exporting the expressions themselves. Display labels that include controls, markup or nonstandard identifiers are redacted. Ordinary identifiers can still reveal details about a schema. Use the bundled fixtures or data you are authorized to share when generating examples.

Raw plans may contain parameters, expressions, settings and object names. Keep them within their approved disclosure scope. The lab benchmarks store raw data only from the isolated synthetic database. See [security boundaries](SECURITY.md) and [benchmark methodology](BENCHMARKS.md).
