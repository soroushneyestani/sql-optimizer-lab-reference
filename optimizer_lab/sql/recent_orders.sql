SELECT id, placed_at, status, amount_cents, note
FROM optimizer_data.orders
WHERE account_id = $1::integer
ORDER BY placed_at DESC, id DESC
LIMIT $2::integer OFFSET $3::integer
