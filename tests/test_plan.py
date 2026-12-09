"""Offline contract and misuse tests for PostgreSQL plans and comparisons."""

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from optimizer_lab.plan import (
    MAX_JSON_DEPTH,
    MAX_PLAN_BYTES,
    PlanError,
    compare,
    normalize,
    parse_plan,
    read_plan,
    render_tree,
)


def plan(node, **fields):
    return parse_plan(json.dumps([{"Plan": node, **fields}]).encode())


class PlanParsingTests(unittest.TestCase):
    def test_unknown_node_without_optional_metrics(self):
        parsed = plan({"Node Type": "Future Scan", "Additional Field": {"new": 1}})
        result = normalize(parsed)
        self.assertIn(b"Additional Field", parsed.raw)
        self.assertEqual(result["plan"]["node_type"], "Future Scan")
        self.assertEqual(result["plan"]["buffers_inclusive"], {})
        self.assertIsNone(result["execution_ms"])
        self.assertEqual(result["plan"]["cardinality"]["state"], "unavailable")

    def test_nested_cte_sort_parallel_join_and_buffers(self):
        path = Path(__file__).with_name("plans") / "nested-parallel.json"
        parsed = read_plan(path)
        result = normalize(parsed)
        root = result["plan"]
        init_plan, sort = root["children"]
        self.assertEqual(parsed.raw, path.read_bytes())
        self.assertEqual(root["workers_launched"], 2)
        self.assertEqual(init_plan["parent_relationship"], "InitPlan")
        self.assertEqual(init_plan["subplan_name"], "CTE lab_filter")
        self.assertEqual(sort["workers"][0]["number"], 0)
        self.assertEqual(sort["sort_key_count"], 1)
        self.assertEqual(sort["children"][0]["join_type"], "Inner")
        self.assertEqual(parsed.root.children[1].sort_keys, ("synthetic_customer.id",))
        self.assertEqual(root["buffers_inclusive"]["Shared Hit Blocks"], 150)
        self.assertEqual(result["planning_buffers"]["Shared Hit Blocks"], 8)
        self.assertEqual(sort["actual_rows_per_loop"], 10.67)
        self.assertEqual(sort["approximate_actual_rows_all_loops"], 32.01)
        self.assertEqual(root["estimated_total_cost"], 5400)
        self.assertEqual(result["planning_ms"], 1.28)
        self.assertEqual(result["execution_ms"], 97.98)
        self.assertEqual(
            {entry["code"] for entry in result["diagnostics"]},
            {"cardinality_gap", "selective_sequential_scan", "sort_spill", "repeated_inner_scan", "temp_io"},
        )

    def test_large_numbers_and_fractional_precision(self):
        raw = b'''[{"Plan": {"Node Type": "Result", "Plan Rows": 9007199254740993,
                "Actual Rows": 9007199254740993.25, "Actual Loops": 2,
                "Shared Read Blocks": 9007199254740995}}]'''
        parsed = parse_plan(raw)
        node = normalize(parsed)["plan"]
        self.assertEqual(parsed.root.actual_rows_per_loop, Decimal("9007199254740993.25"))
        self.assertEqual(node["estimated_rows_per_loop"], 9007199254740993)
        self.assertEqual(node["actual_rows_per_loop"], "9007199254740993.25")
        self.assertEqual(node["approximate_actual_rows_all_loops"], "18014398509481986.50")
        self.assertEqual(node["buffers_inclusive"]["Shared Read Blocks"], 9007199254740995)

    def test_cardinality_for_zero_never_run_and_bitmap_control_nodes(self):
        cases = (
            ("Result", 0, 0, 1, "both_zero", None),
            ("Result", 0, 100, 1, "estimated_zero", None),
            ("Result", 100, 0, 1, "actual_zero", 0),
            ("Result", 100, 0, 0, "unexecuted", None),
            ("BitmapAnd", 100, 0, 1, "unreported", None),
            ("Result", 10, 30, 2, "comparable", 3),
        )
        for kind, estimated, actual, loops, expected_state, ratio in cases:
            with self.subTest(expected_state=expected_state):
                result = normalize(plan({
                    "Node Type": kind, "Plan Rows": estimated, "Actual Rows": actual,
                    "Actual Loops": loops,
                }))
                self.assertEqual(result["plan"]["cardinality"], {
                    "state": expected_state, "actual_over_estimated_ratio": ratio,
                })
                if expected_state == "unreported":
                    self.assertIsNone(result["plan"]["approximate_actual_rows_all_loops"])
                self.assertEqual(bool(result["diagnostics"]), expected_state in {"estimated_zero", "actual_zero"})

    def test_selective_index_diagnostic_requires_evidence(self):
        result = normalize(plan({
            "Node Type": "Seq Scan", "Actual Rows": 100_000, "Actual Loops": 1,
            "Rows Removed by Filter": 100,
        }))
        self.assertEqual(result["diagnostics"], [])

    def test_invalid_json_and_invalid_field_types(self):
        inputs = (
            b"not JSON",
            b'[ { "Plan": { "Node Type": "Result" } }',
            b"\xff",
            b"[]",
            b'[{}, {}]',
            b'[{"Plan":[]}]',
            b'[{"Plan":{}}]',
            b'[{"Plan":{"Node Type":"Result","Node Type":"Result"}}]',
            b'[{"Plan":{"Node Type":false}}]',
            b'[{"Plan":{"Node Type":"Result","Plans":[false]}}]',
            b'[{"Plan":{"Node Type":"Result","Sort Key":"x"}}]',
            b'[{"Plan":{"Node Type":"Result","Actual Rows":NaN}}]',
            b'[{"Plan":{"Node Type":"Result","Actual Rows":-1}}]',
            b'[{"Plan":{"Node Type":"Result","Actual Rows":true}}]',
            b'[{"Plan":{"Node Type":"Result","Actual Rows":1e9999}}]',
            b'[{"Plan":{"Node Type":"Result","Actual Rows":1e-9999}}]',
            b'[{"Plan":{"Node Type":"Result","Actual Loops":0.5}}]',
            b'[{"Plan":{"Node Type":"Result","Workers":[{"Actual Rows":false}]}}]',
        )
        for raw in inputs:
            with self.subTest(raw=raw):
                with self.assertRaises(PlanError):
                    parse_plan(raw)

    def test_size_depth_and_node_limits(self):
        with self.assertRaisesRegex(PlanError, "bytes"):
            parse_plan(b" " * (MAX_PLAN_BYTES + 1))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oversized.json"
            path.write_bytes(b" " * (MAX_PLAN_BYTES + 1))
            with self.assertRaisesRegex(PlanError, "bytes"):
                read_plan(path)
        with self.assertRaisesRegex(PlanError, "nesting"):
            parse_plan(b"[" * (MAX_JSON_DEPTH + 1) + b"]" * (MAX_JSON_DEPTH + 1))
        with patch("optimizer_lab.plan.MAX_PLAN_NODES", 1):
            with self.assertRaisesRegex(PlanError, "nodes"):
                plan({"Node Type": "Result", "Plans": [{"Node Type": "Result"}]})

    def test_expression_and_markdown_injection_not_exposed_in_display(self):
        parsed = plan({
            "Node Type": "Future Scan \u202e",
            "Relation Name": "private@example.invalid\n```<script>",
            "Filter": "data = 'synthetic hidden value'" + ('[{\\\"]}' * MAX_JSON_DEPTH),
            "Group Key": ["<iframe>"],
        })
        output = json.dumps(normalize(parsed)) + render_tree(parsed)
        self.assertEqual(parsed.root.conditions.keys(), {"Filter"})
        self.assertIn("[redacted]", output)
        self.assertIn("Filter", output)
        for secret in ("private@example.invalid", "synthetic hidden value", "```", "<script>", "<iframe>"):
            self.assertNotIn(secret, output)


class PlanComparisonTests(unittest.TestCase):
    def test_explain_reports_root_only_and_observed_index_changes(self):
        before = plan({
            "Node Type": "Seq Scan", "Relation Name": "orders", "Total Cost": 100,
            "Shared Hit Blocks": 10, "Shared Read Blocks": 3,
            "Plans": [{"Node Type": "Result", "Shared Hit Blocks": 6}],
        }, **{"Execution Time": 3})
        after = plan({
            "Node Type": "Index Scan", "Relation Name": "orders", "Total Cost": 15,
            "Index Name": "orders_by_customer", "Actual Loops": 1, "Shared Hit Blocks": 2,
            "Plans": [{"Node Type": "Index Scan", "Index Name": "orders_unused", "Actual Loops": 0}],
        }, **{"Execution Time": 1})
        difference = compare(before, after)
        self.assertTrue(difference["structure_changed"])
        self.assertEqual(difference["observed_indexes"]["added"], ["orders_by_customer", "orders_unused"])
        self.assertEqual(difference["executed_index_nodes"]["added"], ["orders_by_customer"])
        self.assertEqual(len(difference["node_changes"]), 4)
        self.assertEqual(len(difference["edge_changes"]), 2)
        self.assertEqual(difference["root_metric_deltas"], {
            "estimated_total_cost": -85, "planning_ms": None, "execution_ms": -2,
            "buffers_inclusive": {"Shared Hit Blocks": -8, "Shared Read Blocks": None},
        })
        self.assertIn("cost units: 15", render_tree(after))
        self.assertIn("EXPLAIN execution time: 1 ms", render_tree(after))

    def test_comparison_does_not_infer_index_usage(self):
        before = plan({"Node Type": "Seq Scan"})
        after = plan({"Node Type": "Index Scan", "Index Cond": "candidate_idx = 1"})
        self.assertEqual(compare(before, after)["observed_indexes"]["added"], [])

    def test_child_reordering_and_join_roles(self):
        outer = {"Node Type": "Seq Scan", "Relation Name": "a", "Parent Relationship": "Outer"}
        inner = {"Node Type": "Seq Scan", "Relation Name": "b", "Parent Relationship": "Inner"}
        before = plan({"Node Type": "Nested Loop", "Plans": [outer, inner]})
        reordered = plan({"Node Type": "Nested Loop", "Plans": [inner, outer]})
        changed_roles = plan({"Node Type": "Nested Loop", "Plans": [
            {**outer, "Parent Relationship": "Inner"},
            {**inner, "Parent Relationship": "Outer"},
        ]})
        self.assertFalse(compare(before, reordered)["structure_changed"])
        self.assertEqual(compare(before, reordered)["edge_changes"], [])
        self.assertTrue(compare(before, changed_roles)["structure_changed"])
        self.assertEqual(len(compare(before, changed_roles)["edge_changes"]), 4)

    def test_compare_duplicate_children_as_a_multiset(self):
        first = {"Node Type": "Future Scan", "Parent Relationship": "Member"}
        second = {"Node Type": "Seq Scan", "Parent Relationship": "Member"}
        before = plan({"Node Type": "Append", "Plans": [first, second, first]})
        after = plan({"Node Type": "Append", "Plans": [second, first, second]})
        diff = compare(before, after)
        self.assertTrue(diff["structure_changed"])
        self.assertEqual([(item["baseline_count"], item["optimized_count"]) for item in diff["edge_changes"]], [
            (2, 1), (1, 2),
        ])


if __name__ == "__main__":
    unittest.main()
