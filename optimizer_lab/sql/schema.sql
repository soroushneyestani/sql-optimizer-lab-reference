CREATE SCHEMA optimizer_data;

CREATE TABLE optimizer_data.accounts (
    id integer PRIMARY KEY,
    segment text NOT NULL,
    region text NOT NULL
);

CREATE TABLE optimizer_data.orders (
    id bigint PRIMARY KEY,
    account_id integer NOT NULL REFERENCES optimizer_data.accounts (id),
    reference text NOT NULL,
    status text NOT NULL,
    amount_cents integer NOT NULL CHECK (amount_cents > 0),
    placed_at timestamp without time zone NOT NULL,
    note text
);
