# Synthetic fixture

Seed `28121` drives integer formulas over PostgreSQL `generate_series`. Application workloads use scale 1, with 2,000 accounts and 100,000 orders. Each account belongs to a segment and region. Orders include an account foreign key, synthetic reference, lifecycle status, integer amount in cents, synthetic timestamp and nullable note. Account assignment is deliberately skewed toward IDs 1–32. Every fourth order has a SQL NULL note. Some timestamps repeat, so the pagination query includes the order ID as a tie-breaker.

`fixtures verify` checks expected counts and emits segment/status distributions and a fingerprint. The digest uses stable, bucketed, ID-ordered SQL row representations and a SHA-256 over the bucket checksums. There is no data import. The SQL can be inspected in [schema.sql](../optimizer_lab/sql/schema.sql), [seed_accounts.sql](../optimizer_lab/sql/seed_accounts.sql), [seed_orders.sql](../optimizer_lab/sql/seed_orders.sql) and [fixture_digest.sql](../optimizer_lab/sql/fixture_digest.sql).

The loader uses the fixed seed, locale, time zone and schema. PostgreSQL planner statistics gathered by `ANALYZE` can vary between otherwise identical database builds. Compare fixture hashes for data equivalence and inspect actual plans for plan equivalence.

Native Windows PostgreSQL 18.7 verified scale 1 with 20 specialty, 1,780 standard and 200 wholesale accounts. The orders comprised 69,933 closed, 22,066 open, 4,001 returned and 4,000 void orders. Account 13 had 1,875 orders. There were 25,000 NULL notes. The logical fixture SHA-256 was `f6c8c8e68abfbb4332164b20529aec55748ac13327a83cb8612be9e3ed0b2f34`.
