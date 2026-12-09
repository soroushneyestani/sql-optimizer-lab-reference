"""The reviewed, parameterized SQL catalog for the synthetic lab."""

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType


_SQL_DIR = Path(__file__).with_name("sql")


def read_sql(filename: str) -> str:
    return (_SQL_DIR / filename).read_text(encoding="utf-8").strip()


@dataclass(frozen=True)
class Workload:
    id: str
    description: str
    query: str
    parameters: tuple[str | int, ...]
    ordered: bool
    index_name: str
    index_sql: str


WORKLOADS = MappingProxyType({
    "order-lookup": Workload(
        "order-lookup",
        "Find an order by a selective synthetic reference.",
        read_sql("order_lookup.sql"),
        ("SYN-42017",),
        False,
        "orders_reference_idx",
        "CREATE INDEX orders_reference_idx ON optimizer_data.orders (reference)",
    ),
    "segment-orders": Workload(
        "segment-orders",
        "Aggregate returned orders for the small specialty account segment.",
        read_sql("segment_orders.sql"),
        ("specialty", "returned"),
        False,
        "orders_account_status_idx",
        "CREATE INDEX orders_account_status_idx ON optimizer_data.orders "
        "(account_id, status) INCLUDE (amount_cents)",
    ),
    "recent-orders": Workload(
        "recent-orders",
        "Read a stable page of recent orders for a skewed high-volume account.",
        read_sql("recent_orders.sql"),
        (13, 30, 10),
        True,
        "orders_account_recent_idx",
        "CREATE INDEX orders_account_recent_idx ON optimizer_data.orders "
        "(account_id, placed_at DESC, id DESC)",
    ),
})
