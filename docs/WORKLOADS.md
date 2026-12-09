# Workloads and hypotheses

| Workload ID | Reviewed parameters | Index experiment | Expected effect to test |
| --- | --- | --- | --- |
| `order-lookup` | `SYN-42017` | B-tree on `orders(reference)` | A point lookup can avoid scanning the full table. |
| `segment-orders` | `specialty`, `returned` | B-tree on `orders(account_id, status) INCLUDE (amount_cents)` | Find matching orders from the account side and provide amount values for aggregation. |
| `recent-orders` | Account `13`, limit `30`, offset `10` | B-tree on `orders(account_id, placed_at DESC, id DESC)` | Read an account's entries in the requested order and stop after the page boundary. |

Each workload changes its own index on the same loaded fixture, verifies the catalog state and refreshes statistics after changes. Indexes are ordinary non-unique B-trees. Leading account keys serve account equality filters, trailing keys provide narrower status selection or ordered retrieval. The included amount column adds storage and allows covering aggregation access when the planner and visibility map permit it.

The baseline keeps primary-key indexes from the schema. Each experiment measures read queries before and after the proposed index. The reports record the added index size. Future inserts, deletes and updates can pay index maintenance and storage costs. This version does not time writes. A low-selectivity or changed workload may justify a scan even with an index available.
