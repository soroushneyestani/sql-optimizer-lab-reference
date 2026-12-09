INSERT INTO optimizer_data.accounts (id, segment, region)
SELECT account_id,
       CASE
           WHEN account_id % 100 = 97 THEN 'specialty'
           WHEN account_id % 10 = 1 THEN 'wholesale'
           ELSE 'standard'
       END,
       (ARRAY['north', 'south', 'west', 'east'])[1 + (account_id / 100 + account_id + $2::integer) % 4]
FROM generate_series(1, $1::integer) AS synthetic(account_id);
