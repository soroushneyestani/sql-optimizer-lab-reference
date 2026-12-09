# SQL Query Optimizer Lab benchmark

Run f6f558b8f99543e7a38c4ef5b7021b3f (full).

Each sample times a normal SELECT and full result retrieval and decoding over loopback. The result comparison runs outside the timer. Plans are captured separately with profiling enabled. Times are warmed measurements from this environment. Index creation, maintenance, concurrency and cold-cache behavior are outside the latency sample.

The JSON export contains the environment, exact SQL, fixture fingerprint, normalized plans and raw samples.

## order-lookup

Find an order by a selective synthetic reference.

| Variant | Samples | Failed samples | p50 (ms) | p95 (ms) | EXPLAIN execution (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| baseline | 40 | 0 | 9.570300 | 10.469600 | 9.475 |
| optimized | 40 | 0 | 0.285800 | 0.330100 | 0.018 |

All results matched (1 rows per query). In the optimized variant, p50 fell and p95 fell. The added index occupies 3162112 bytes.

### Baseline plan

```text
Seq Scan | relation: orders | cost units: 2301.00 | estimated rows/loop: 1 | actual rows/loop: 1.00 | actual total ms/loop: 9.455 | loops: 1
Planning time: 0.087 ms
EXPLAIN execution time: 9.475 ms
Root buffers (inclusive): Shared Hit Blocks=1051, Shared Read Blocks=0, Shared Dirtied Blocks=0, Shared Written Blocks=0, Local Hit Blocks=0, Local Read Blocks=0, Local Dirtied Blocks=0, Local Written Blocks=0, Temp Read Blocks=0, Temp Written Blocks=0
root: Many reported rows were filtered. Test a targeted index if the workload warrants it.
```

### Optimized plan

```text
Index Scan | relation: orders | index: orders_reference_idx | cost units: 8.44 | estimated rows/loop: 1 | actual rows/loop: 1.00 | actual total ms/loop: 0.009 | loops: 1
Planning time: 0.049 ms
EXPLAIN execution time: 0.018 ms
Root buffers (inclusive): Shared Hit Blocks=4, Shared Read Blocks=0, Shared Dirtied Blocks=0, Shared Written Blocks=0, Local Hit Blocks=0, Local Read Blocks=0, Local Dirtied Blocks=0, Local Written Blocks=0, Temp Read Blocks=0, Temp Written Blocks=0
```

## segment-orders

Aggregate returned orders for the small specialty account segment.

| Variant | Samples | Failed samples | p50 (ms) | p95 (ms) | EXPLAIN execution (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| baseline | 40 | 0 | 9.309600 | 9.872400 | 8.590 |
| optimized | 40 | 0 | 0.708600 | 0.828200 | 0.319 |

All results matched (4 rows per query). In the optimized variant, p50 fell and p95 fell. The added index occupies 3219456 bytes.

### Baseline plan

```text
Aggregate | strategy: Sorted | cost units: 2351.31 | estimated rows/loop: 4 | actual rows/loop: 4.00 | actual total ms/loop: 8.553 | loops: 1
  - Sort | role: Outer | cost units: 2350.97 | estimated rows/loop: 40 | actual rows/loop: 20.00 | actual total ms/loop: 8.543 | loops: 1
    - Hash Join | role: Outer | join: Inner | cost units: 2349.81 | estimated rows/loop: 40 | actual rows/loop: 20.00 | actual total ms/loop: 8.526 | loops: 1
      - Seq Scan | relation: orders | role: Outer | cost units: 2301.00 | estimated rows/loop: 4013 | actual rows/loop: 4001.00 | actual total ms/loop: 8.143 | loops: 1
      - Hash | role: Inner | cost units: 38.00 | estimated rows/loop: 20 | actual rows/loop: 20.00 | actual total ms/loop: 0.144 | loops: 1
        - Seq Scan | relation: accounts | role: Outer | cost units: 38.00 | estimated rows/loop: 20 | actual rows/loop: 20.00 | actual total ms/loop: 0.137 | loops: 1
Planning time: 0.220 ms
EXPLAIN execution time: 8.590 ms
Root buffers (inclusive): Shared Hit Blocks=1064, Shared Read Blocks=0, Shared Dirtied Blocks=0, Shared Written Blocks=0, Local Hit Blocks=0, Local Read Blocks=0, Local Dirtied Blocks=0, Local Written Blocks=0, Temp Read Blocks=0, Temp Written Blocks=0
root.0.0.0: Many reported rows were filtered. Test a targeted index if the workload warrants it.
```

### Optimized plan

```text
Aggregate | strategy: Sorted | cost units: 284.12 | estimated rows/loop: 4 | actual rows/loop: 4.00 | actual total ms/loop: 0.299 | loops: 1
  - Sort | role: Outer | cost units: 283.76 | estimated rows/loop: 42 | actual rows/loop: 20.00 | actual total ms/loop: 0.293 | loops: 1
    - Nested Loop | role: Outer | join: Inner | cost units: 282.53 | estimated rows/loop: 42 | actual rows/loop: 20.00 | actual total ms/loop: 0.282 | loops: 1
      - Seq Scan | relation: accounts | role: Outer | cost units: 38.00 | estimated rows/loop: 20 | actual rows/loop: 20.00 | actual total ms/loop: 0.131 | loops: 1
      - Bitmap Heap Scan | relation: orders | role: Inner | cost units: 12.21 | estimated rows/loop: 2 | actual rows/loop: 1.00 | actual total ms/loop: 0.004 | loops: 20
        - Bitmap Index Scan | index: orders_account_status_idx | role: Outer | cost units: 4.44 | estimated rows/loop: 2 | actual rows/loop: 1.00 | actual total ms/loop: 0.002 | loops: 20
Planning time: 0.157 ms
EXPLAIN execution time: 0.319 ms
Root buffers (inclusive): Shared Hit Blocks=93, Shared Read Blocks=0, Shared Dirtied Blocks=0, Shared Written Blocks=0, Local Hit Blocks=0, Local Read Blocks=0, Local Dirtied Blocks=0, Local Written Blocks=0, Temp Read Blocks=0, Temp Written Blocks=0
```

## recent-orders

Read a stable page of recent orders for a skewed high-volume account.

| Variant | Samples | Failed samples | p50 (ms) | p95 (ms) | EXPLAIN execution (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| baseline | 40 | 0 | 8.659500 | 9.510400 | 7.034 |
| optimized | 40 | 0 | 0.630200 | 0.823500 | 0.034 |

All results matched (30 rows per query). In the optimized variant, p50 fell and p95 fell. The added index occupies 4079616 bytes.

### Baseline plan

```text
Limit | cost units: 2360.75 | estimated rows/loop: 30 | actual rows/loop: 30.00 | actual total ms/loop: 7.019 | loops: 1
  - Sort | role: Outer | cost units: 2365.36 | estimated rows/loop: 1887 | actual rows/loop: 40.00 | actual total ms/loop: 7.016 | loops: 1
    - Seq Scan | relation: orders | role: Outer | cost units: 2301.00 | estimated rows/loop: 1887 | actual rows/loop: 1875.00 | actual total ms/loop: 6.741 | loops: 1
Planning time: 0.080 ms
EXPLAIN execution time: 7.034 ms
Root buffers (inclusive): Shared Hit Blocks=1051, Shared Read Blocks=0, Shared Dirtied Blocks=0, Shared Written Blocks=0, Local Hit Blocks=0, Local Read Blocks=0, Local Dirtied Blocks=0, Local Written Blocks=0, Temp Read Blocks=0, Temp Written Blocks=0
root.0: Review statistics and selectivity. Early termination may affect reported rows.
root.0.0: Many reported rows were filtered. Test a targeted index if the workload warrants it.
```

### Optimized plan

```text
Limit | cost units: 87.80 | estimated rows/loop: 30 | actual rows/loop: 30.00 | actual total ms/loop: 0.025 | loops: 1
  - Index Scan | relation: orders | index: orders_account_recent_idx | role: Outer | cost units: 3976.16 | estimated rows/loop: 1820 | actual rows/loop: 40.00 | actual total ms/loop: 0.022 | loops: 1
Planning time: 0.072 ms
EXPLAIN execution time: 0.034 ms
Root buffers (inclusive): Shared Hit Blocks=39, Shared Read Blocks=0, Shared Dirtied Blocks=0, Shared Written Blocks=0, Local Hit Blocks=0, Local Read Blocks=0, Local Dirtied Blocks=0, Local Written Blocks=0, Temp Read Blocks=0, Temp Written Blocks=0
root.0: Review statistics and selectivity. Early termination may affect reported rows.
```
