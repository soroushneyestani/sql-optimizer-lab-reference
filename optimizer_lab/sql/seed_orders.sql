INSERT INTO optimizer_data.orders (id, account_id, reference, status, amount_cents, placed_at, note)
SELECT order_id,
       CASE
           WHEN (order_id + $3::integer) % 20 < 11
               THEN 1 + (order_id * 37 + $3::integer) % 32
           ELSE 33 + (order_id * 97 + $3::integer) % ($2::integer - 32)
       END,
       'SYN-' || order_id,
       CASE
           WHEN status_roll < 4 THEN 'returned'
           WHEN status_roll < 74 THEN 'closed'
           WHEN status_roll < 96 THEN 'open'
           ELSE 'void'
       END,
       100 + (order_id * 51 + $3::integer) % 65001,
       timestamp '2024-01-01 00:00:00' + ((order_id / 64) * 311 % 86401) * interval '1 minute',
       CASE WHEN order_id % 4 = 0 THEN NULL ELSE 'synthetic-order' END
FROM generate_series(1, $1::integer) AS synthetic(order_id)
CROSS JOIN LATERAL (VALUES ((order_id * 97 + (order_id / 31) * 17 + $3::integer) % 100))
    AS distribution(status_roll);
