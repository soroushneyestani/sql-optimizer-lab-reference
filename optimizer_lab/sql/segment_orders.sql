SELECT accounts.region, count(*) AS order_count, sum(orders.amount_cents) AS total_cents
FROM optimizer_data.accounts AS accounts
JOIN optimizer_data.orders AS orders ON orders.account_id = accounts.id
WHERE accounts.segment = $1::text AND orders.status = $2::text
GROUP BY accounts.region
