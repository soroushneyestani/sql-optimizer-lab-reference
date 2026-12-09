"""Bounded PostgreSQL EXPLAIN JSON parsing and structural comparison."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Self

MAX_PLAN_BYTES = 4 * 1024 * 1024
MAX_JSON_DEPTH = 96
MAX_PLAN_NODES = 4096

type Number = int | Decimal

BUFFER_FIELDS = tuple(
    f"{scope} {action} Blocks"
    for scope, actions in (
        ("Shared", ("Hit", "Read", "Dirtied", "Written")),
        ("Local", ("Hit", "Read", "Dirtied", "Written")),
        ("Temp", ("Read", "Written")),
    )
    for action in actions
)
CONDITION_FIELDS = (
    "Filter", "Index Cond", "Recheck Cond", "Join Filter", "Hash Cond",
    "Merge Cond", "One-Time Filter", "TID Cond", "Run Condition", "Conflict Filter",
)
SAFE_LABEL = re.compile(r"[A-Za-z][A-Za-z0-9 _-]{0,127}\Z")
SAFE_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_$]{0,127}\Z")


class PlanError(ValueError):
    """The input is invalid, unsupported or exceeds an analysis limit."""


@dataclass(frozen=True, slots=True)
class PlanNode:
    node_type: str
    relation_name: str | None
    index_name: str | None
    relationship: str | None
    subplan_name: str | None
    join_type: str | None
    strategy: str | None
    partial_mode: str | None
    startup_cost: Number | None
    total_cost: Number | None
    estimated_rows: Number | None
    actual_rows_per_loop: Number | None
    actual_startup_ms_per_loop: Number | None
    actual_total_ms_per_loop: Number | None
    loops: int | None
    rows_filtered_per_loop: Number | None
    buffers: dict[str, int]
    conditions: dict[str, str]
    sort_keys: tuple[str, ...]
    group_keys: tuple[str, ...]
    sort_method: str | None
    sort_space_type: str | None
    parallel_aware: bool | None
    workers_planned: int | None
    workers_launched: int | None
    workers: tuple[dict[str, object], ...]
    children: tuple[Self, ...]


@dataclass(frozen=True, slots=True)
class ExplainPlan:
    raw: bytes
    root: PlanNode
    planning_ms: Number | None
    execution_ms: Number | None
    planning_buffers: dict[str, int]


def _validate_depth(text: str) -> None:
    depth = 0
    quoted = False
    escaped = False
    for character in text:
        if quoted:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quoted = False
        elif character == '"':
            quoted = True
        elif character in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise PlanError(f"Plan JSON exceeds nesting depth {MAX_JSON_DEPTH}.")
        elif character in "]}":
            depth -= 1


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise PlanError("Plan JSON contains a duplicate object key.")
    return mapping


def _reject_constant(_value: str) -> None:
    raise PlanError("Plan JSON contains a non-finite number.")


def _object(value: object, field: str) -> dict:
    if not isinstance(value, dict):
        raise PlanError(f"{field} must be a JSON object.")
    return value


def _objects(mapping: dict, field: str) -> tuple[dict, ...]:
    values = mapping.get(field, [])
    if not isinstance(values, list):
        raise PlanError(f"{field} must be a JSON array.")
    return tuple(_object(value, field) for value in values)


def _string(mapping: dict, field: str) -> str | None:
    value = mapping.get(field)
    if value is not None and not isinstance(value, str):
        raise PlanError(f"{field} must be a string.")
    return value


def _strings(mapping: dict, field: str) -> tuple[str, ...]:
    values = mapping.get(field, [])
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise PlanError(f"{field} must be an array of strings.")
    return tuple(values)


def _boolean(mapping: dict, field: str) -> bool | None:
    value = mapping.get(field)
    if value is not None and not isinstance(value, bool):
        raise PlanError(f"{field} must be a Boolean.")
    return value


def _number(mapping: dict, field: str) -> Number | None:
    value = mapping.get(field)
    if value is None:
        return None
    if type(value) not in (int, Decimal) or value < 0:
        raise PlanError(f"{field} must be a nonnegative number.")
    if value and not -100 <= Decimal(value).adjusted() < 100:
        raise PlanError(f"{field} falls outside the supported numeric range.")
    return value


def _integer(mapping: dict, field: str) -> int | None:
    value = _number(mapping, field)
    if value is None:
        return None
    integer = int(value)
    if integer != value:
        raise PlanError(f"{field} must be an integer.")
    return integer


def _buffers(mapping: dict) -> dict[str, int]:
    return {
        key: value for key in BUFFER_FIELDS
        if (value := _integer(mapping, key)) is not None
    }


def _parse_node(mapping: dict, nodes_left: list[int]) -> PlanNode:
    nodes_left[0] -= 1
    if nodes_left[0] < 0:
        raise PlanError(f"Plan exceeds {MAX_PLAN_NODES} nodes.")
    node_type = _string(mapping, "Node Type")
    if not node_type or not node_type.strip():
        raise PlanError("Plan node is missing a nonempty Node Type.")
    return PlanNode(
        node_type=node_type,
        relation_name=_string(mapping, "Relation Name"),
        index_name=_string(mapping, "Index Name"),
        relationship=_string(mapping, "Parent Relationship"),
        subplan_name=_string(mapping, "Subplan Name"),
        join_type=_string(mapping, "Join Type"),
        strategy=_string(mapping, "Strategy"),
        partial_mode=_string(mapping, "Partial Mode"),
        startup_cost=_number(mapping, "Startup Cost"),
        total_cost=_number(mapping, "Total Cost"),
        estimated_rows=_number(mapping, "Plan Rows"),
        actual_rows_per_loop=_number(mapping, "Actual Rows"),
        actual_startup_ms_per_loop=_number(mapping, "Actual Startup Time"),
        actual_total_ms_per_loop=_number(mapping, "Actual Total Time"),
        loops=_integer(mapping, "Actual Loops"),
        rows_filtered_per_loop=_number(mapping, "Rows Removed by Filter"),
        buffers=_buffers(mapping),
        conditions={
            key: value for key in CONDITION_FIELDS
            if (value := _string(mapping, key)) is not None
        },
        sort_keys=_strings(mapping, "Sort Key"),
        group_keys=_strings(mapping, "Group Key"),
        sort_method=_string(mapping, "Sort Method"),
        sort_space_type=_string(mapping, "Sort Space Type"),
        parallel_aware=_boolean(mapping, "Parallel Aware"),
        workers_planned=_integer(mapping, "Workers Planned"),
        workers_launched=_integer(mapping, "Workers Launched"),
        workers=tuple(_worker(worker) for worker in _objects(mapping, "Workers")),
        children=tuple(_parse_node(child, nodes_left) for child in _objects(mapping, "Plans")),
    )


def parse_plan(raw: bytes) -> ExplainPlan:
    """Parse one statement from the JSON envelope emitted by PostgreSQL."""
    if len(raw) > MAX_PLAN_BYTES:
        raise PlanError(f"Plan JSON exceeds {MAX_PLAN_BYTES} bytes.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise PlanError("Plan JSON must use UTF-8.") from None
    _validate_depth(text)
    try:
        document = json.loads(
            text, object_pairs_hook=_unique_keys, parse_float=Decimal,
            parse_constant=_reject_constant,
        )
    except PlanError:
        raise
    except (ValueError, ArithmeticError):
        raise PlanError("Malformed plan JSON.") from None
    if not isinstance(document, list) or len(document) != 1:
        raise PlanError("Expected the PostgreSQL JSON array for exactly one statement.")
    statement = _object(document[0], "Statement")
    return ExplainPlan(
        raw=raw,
        root=_parse_node(_object(statement.get("Plan"), "Plan"), [MAX_PLAN_NODES]),
        planning_ms=_number(statement, "Planning Time"),
        execution_ms=_number(statement, "Execution Time"),
        planning_buffers=_buffers(_object(statement.get("Planning", {}), "Planning")),
    )


def read_plan(path: Path) -> ExplainPlan:
    """Read a bounded UTF-8 plan without allocating the rest of an oversized file."""
    with path.open("rb") as source:
        return parse_plan(source.read(MAX_PLAN_BYTES + 1))


def _display(value: str | None, *, identifier: bool = False) -> str | None:
    if value is None:
        return None
    pattern = SAFE_IDENTIFIER if identifier else SAFE_LABEL
    return value if pattern.fullmatch(value) else "[redacted]"


def _json_number(value: Number | None) -> int | float | str | None:
    if value is None or isinstance(value, int):
        return value
    if value == value.to_integral_value():
        return int(value)
    approximate = float(value)
    # Keep unusually precise imported numbers without rounding them to a binary float.
    return approximate if Decimal(str(approximate)) == value else str(value)


def _product(value: Number | None, loops: int | None) -> Number | None:
    if value is None or loops is None:
        return None
    with localcontext() as context:
        context.prec = 200
        return value * loops


def _cardinality(node: PlanNode) -> tuple[str, Decimal | None]:
    estimated = node.estimated_rows
    actual = node.actual_rows_per_loop
    if node.node_type in {"BitmapAnd", "BitmapOr"}:
        return "unreported", None
    if node.loops is None or estimated is None or actual is None:
        return "unavailable", None
    if node.loops == 0:
        return "unexecuted", None
    if estimated == actual == 0:
        return "both_zero", None
    if estimated == 0:
        return "estimated_zero", None
    if actual == 0:
        return "actual_zero", Decimal(0)
    return "comparable", Decimal(actual) / Decimal(estimated)


def _worker(worker: dict) -> dict:
    return {
        "number": _integer(worker, "Worker Number"),
        "actual_rows_per_loop": _json_number(_number(worker, "Actual Rows")),
        "actual_startup_ms_per_loop": _json_number(_number(worker, "Actual Startup Time")),
        "actual_total_ms_per_loop": _json_number(_number(worker, "Actual Total Time")),
        "actual_loops": _integer(worker, "Actual Loops"),
        "buffers_inclusive": _buffers(worker),
        "sort_method": _display(_string(worker, "Sort Method")),
        "sort_space_type": _display(_string(worker, "Sort Space Type")),
    }


def _normalized_node(node: PlanNode) -> dict:
    cardinality, ratio = _cardinality(node)
    return {
        "node_type": _display(node.node_type),
        "relation_name": _display(node.relation_name, identifier=True),
        "index_name": _display(node.index_name, identifier=True),
        "parent_relationship": _display(node.relationship),
        "subplan_name": _display(node.subplan_name),
        "join_type": _display(node.join_type),
        "strategy": _display(node.strategy),
        "partial_mode": _display(node.partial_mode),
        "estimated_startup_cost": _json_number(node.startup_cost),
        "estimated_total_cost": _json_number(node.total_cost),
        "estimated_rows_per_loop": _json_number(node.estimated_rows),
        "actual_rows_per_loop": _json_number(node.actual_rows_per_loop),
        "actual_startup_ms_per_loop": _json_number(node.actual_startup_ms_per_loop),
        "actual_total_ms_per_loop": _json_number(node.actual_total_ms_per_loop),
        "actual_loops": node.loops,
        "approximate_actual_rows_all_loops": _json_number(
            None if cardinality == "unreported" else _product(node.actual_rows_per_loop, node.loops)
        ),
        "rows_filtered_per_loop": _json_number(node.rows_filtered_per_loop),
        "cardinality": {
            "state": cardinality,
            "actual_over_estimated_ratio": None if ratio is None else float(ratio),
        },
        "buffers_inclusive": dict(node.buffers),
        "condition_fields": list(node.conditions),
        "sort_key_count": len(node.sort_keys),
        "group_key_count": len(node.group_keys),
        "sort_method": _display(node.sort_method),
        "sort_space_type": _display(node.sort_space_type),
        "parallel_aware": node.parallel_aware,
        "workers_planned": node.workers_planned,
        "workers_launched": node.workers_launched,
        "workers": list(node.workers),
        "children": [_normalized_node(child) for child in node.children],
    }


def _walk(node: PlanNode, path: str = "root") -> Iterator[tuple[str, PlanNode]]:
    yield path, node
    for ordinal, child in enumerate(node.children):
        yield from _walk(child, f"{path}.{ordinal}")


def _node_diagnostics(node: PlanNode) -> Iterator[tuple[str, str]]:
    state, ratio = _cardinality(node)
    comparable = state in {"comparable", "estimated_zero", "actual_zero"}
    actual, estimated = node.actual_rows_per_loop, node.estimated_rows
    if comparable and actual is not None and estimated is not None:
        if abs(actual - estimated) >= 10 and (ratio is None or ratio >= 10 or ratio <= Decimal("0.1")):
            yield (
                "cardinality_gap",
                "Review statistics and selectivity. Early termination may affect reported rows.",
            )

    if node.node_type == "Seq Scan" and node.loops and node.actual_rows_per_loop is not None:
        filtered = node.rows_filtered_per_loop or 0
        examined = node.actual_rows_per_loop + filtered
        if examined >= 10_000 and filtered >= examined * Decimal("0.9"):
            yield (
                "selective_sequential_scan",
                "Many reported rows were filtered. Test a targeted index if the workload warrants it.",
            )

    if node.sort_space_type == "Disk" or any(
        worker.get("sort_space_type") == "Disk" for worker in node.workers
    ):
        yield "sort_spill", "PostgreSQL reported disk-backed sort space. Review ordering and memory trade-offs."

    if node.node_type == "Nested Loop" and any(
        child.relationship == "Inner" and (child.loops or 0) >= 1_000
        for child in node.children
    ):
        yield "repeated_inner_scan", "The inner branch ran at least 1,000 times. Review loop costs and access paths."


def _diagnostics(plan: ExplainPlan) -> list[dict[str, str]]:
    diagnostics = [
        {"path": path, "code": code, "suggestion": message}
        for path, node in _walk(plan.root)
        for code, message in _node_diagnostics(node)
    ]
    if plan.root.buffers.get("Temp Read Blocks", 0) + plan.root.buffers.get("Temp Written Blocks", 0) >= 256:
        diagnostics.append({
            "path": "root", "code": "temp_io", "suggestion":
            "Root counters report substantial temporary blocks. Check sort, hash and materialization nodes.",
        })
    return diagnostics


def normalize(plan: ExplainPlan) -> dict:
    """Produce a JSON report without expressions and nonstandard display labels."""
    return {
        "plan": _normalized_node(plan.root),
        "planning_ms": _json_number(plan.planning_ms),
        "execution_ms": _json_number(plan.execution_ms),
        "planning_buffers": dict(plan.planning_buffers),
        "diagnostics": _diagnostics(plan),
    }


def _identity(node: PlanNode) -> tuple[str, ...]:
    return tuple(value or "" for value in (
        node.node_type, node.relation_name, node.index_name, node.relationship,
        node.subplan_name, node.join_type, node.strategy, node.partial_mode,
    ))


def _structure(node: PlanNode) -> tuple:
    return _identity(node), tuple(sorted(_structure(child) for child in node.children))


def _node_label(identity: tuple[str, ...]) -> dict[str, str | None]:
    node_type, relation, index, relationship, subplan, join, strategy, mode = identity
    return {
        "node_type": _display(node_type),
        "relation_name": _display(relation or None, identifier=True),
        "index_name": _display(index or None, identifier=True),
        "parent_relationship": _display(relationship or None),
        "subplan_name": _display(subplan or None),
        "join_type": _display(join or None),
        "strategy": _display(strategy or None),
        "partial_mode": _display(mode or None),
    }


def _edges(root: PlanNode) -> Counter:
    return Counter(
        (_identity(node), _identity(child))
        for _, node in _walk(root)
        for child in node.children
    )


def _count_changes(baseline: Counter, optimized: Counter):
    for item in sorted(baseline.keys() | optimized.keys()):
        if baseline[item] != optimized[item]:
            yield item, {"baseline_count": baseline[item], "optimized_count": optimized[item]}


def _delta(before: Number | None, after: Number | None) -> int | float | str | None:
    if before is None or after is None:
        return None
    with localcontext() as context:
        context.prec = 200
        return _json_number(after - before)


def _index_changes(before: set[str], after: set[str]) -> dict:
    return {
        variant: [_display(name, identifier=True) for name in sorted(names)]
        for variant, names in (
            ("baseline", before), ("optimized", after),
            ("added", after - before), ("removed", before - after),
        )
    }


def compare(baseline: ExplainPlan, optimized: ExplainPlan) -> dict:
    """Compare operator trees and root metrics without double-counting children."""
    before_nodes = tuple(node for _, node in _walk(baseline.root))
    after_nodes = tuple(node for _, node in _walk(optimized.root))
    before_indexes = {node.index_name for node in before_nodes if node.index_name}
    after_indexes = {node.index_name for node in after_nodes if node.index_name}
    before_executed = {node.index_name for node in before_nodes if node.index_name and node.loops}
    after_executed = {node.index_name for node in after_nodes if node.index_name and node.loops}
    before_counts = Counter(map(_identity, before_nodes))
    after_counts = Counter(map(_identity, after_nodes))
    return {
        "structure_changed": _structure(baseline.root) != _structure(optimized.root),
        "observed_indexes": _index_changes(before_indexes, after_indexes),
        "executed_index_nodes": _index_changes(before_executed, after_executed),
        "node_changes": [
            {"node": _node_label(identity), **counts}
            for identity, counts in _count_changes(before_counts, after_counts)
        ],
        "edge_changes": [
            {"parent": _node_label(parent), "child": _node_label(child), **counts}
            for (parent, child), counts in _count_changes(_edges(baseline.root), _edges(optimized.root))
        ],
        "root_metric_deltas": {
            "estimated_total_cost": _delta(baseline.root.total_cost, optimized.root.total_cost),
            "planning_ms": _delta(baseline.planning_ms, optimized.planning_ms),
            "execution_ms": _delta(baseline.execution_ms, optimized.execution_ms),
            "buffers_inclusive": {
                key: _delta(baseline.root.buffers.get(key), optimized.root.buffers.get(key))
                for key in BUFFER_FIELDS
                if key in baseline.root.buffers or key in optimized.root.buffers
            },
        },
    }


def render_tree(plan: ExplainPlan) -> str:
    """Display plan hierarchy using single-line, sanitized labels."""
    lines = []
    for path, node in _walk(plan.root):
        depth = path.count(".")
        fields = [
            ("relation", _display(node.relation_name, identifier=True)),
            ("index", _display(node.index_name, identifier=True)),
            ("role", _display(node.relationship)),
            ("join", _display(node.join_type)),
            ("strategy", _display(node.strategy)),
            ("cost units", node.total_cost),
            ("estimated rows/loop", node.estimated_rows),
            ("actual rows/loop", node.actual_rows_per_loop),
            ("actual total ms/loop", node.actual_total_ms_per_loop),
            ("loops", node.loops),
        ]
        details = " | ".join(f"{label}: {value}" for label, value in fields if value is not None)
        prefix = "  " * depth + ("- " if depth else "")
        lines.append(prefix + str(_display(node.node_type)) + (f" | {details}" if details else ""))
    if plan.planning_ms is not None:
        lines.append(f"Planning time: {plan.planning_ms} ms")
    if plan.execution_ms is not None:
        lines.append(f"EXPLAIN execution time: {plan.execution_ms} ms")
    if plan.root.buffers:
        counts = ", ".join(f"{name}={value}" for name, value in plan.root.buffers.items())
        lines.append(f"Root buffers (inclusive): {counts}")
    lines.extend(f"{entry['path']}: {entry['suggestion']}" for entry in _diagnostics(plan))
    return "\n".join(lines)
