WITH pieces AS (
    SELECT 'accounts' AS relation, (id - 1) / 4000 AS bucket,
           encode(sha256(convert_to(string_agg(
                json_build_array(id, segment, region)::text, E'\n' ORDER BY id
           ), 'UTF8')), 'hex') AS digest
    FROM optimizer_data.accounts
    GROUP BY (id - 1) / 4000
    UNION ALL
    SELECT 'orders' AS relation, (id - 1) / 4000 AS bucket,
           encode(sha256(convert_to(string_agg(
                json_build_array(id, account_id, reference, status, amount_cents, placed_at, note)::text,
                E'\n' ORDER BY id
           ), 'UTF8')), 'hex') AS digest
    FROM optimizer_data.orders
    GROUP BY (id - 1) / 4000
)
SELECT relation, bucket, digest FROM pieces ORDER BY relation COLLATE "C", bucket
