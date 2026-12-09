SELECT id, account_id, reference, status, amount_cents, placed_at, note
FROM optimizer_data.orders
WHERE reference = $1::text
