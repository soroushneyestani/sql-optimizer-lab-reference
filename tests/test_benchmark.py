import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optimizer_lab.__main__ import main
from optimizer_lab.benchmark import _measure, _summarize, canonical_rows, create_output, percentile
from optimizer_lab.database import LabError
from optimizer_lab.workloads import WORKLOADS


class BenchmarkTests(unittest.TestCase):
    def test_nearest_rank_on_small_and_large_samples(self):
        self.assertEqual(percentile([4], 0.95), 4)
        self.assertEqual(percentile([8, 1, 4, 3], 0.50), 3)
        self.assertEqual(percentile(list(range(1, 41)), 0.95), 38)
        self.assertEqual(percentile(list(range(1, 101)), 0.14), 14)
        self.assertEqual(percentile([2, 1], 1), 2)

    def test_bad_samples_and_probabilities(self):
        for samples in ([], [0], [-1], [1.5], [True]):
            with self.subTest(samples=samples), self.assertRaises(ValueError):
                percentile(samples, 0.50)
        for probability in (-1, 0, 1.1, float("nan")):
            with self.subTest(probability=probability), self.assertRaises(ValueError):
                percentile([3], probability)

    def test_equivalence_handles_null_order_and_duplicate_rows(self):
        first = [[None, "1.010"], ["null", "2"], [None, "1.010"]]
        reshuffled = [first[1], first[2], first[0]]
        self.assertEqual(canonical_rows(first, False), canonical_rows(reshuffled, False))
        self.assertNotEqual(canonical_rows(first, True), canonical_rows(reshuffled, True))
        self.assertNotEqual(canonical_rows(first, False), canonical_rows(first[:-1], False))
        self.assertNotEqual(canonical_rows([[None]], False), canonical_rows([["null"]], False))

    def test_near_resolution_has_no_ratio_and_failures_are_counted(self):
        summary = _summarize([
            {"variant": "baseline", "status": "ok", "elapsed_ns": 2},
            {"variant": "baseline", "status": "timeout", "elapsed_ns": 10},
            {"variant": "optimized", "status": "ok", "elapsed_ns": 1},
        ], resolution_ns=1)
        self.assertEqual(summary["baseline"]["failures"], {"timeout": 1})
        self.assertEqual(summary["baseline"]["samples"], 1)
        self.assertIsNone(summary["change"]["p50_ns"]["baseline_over_optimized"])

    def test_measurement_failure_preserves_attempt_and_aborts(self):
        class Fixture:
            calls = 0

            def rows(self, _workload):
                self.calls += 1
                if self.calls == 3:
                    raise LabError("statement timeout")
                return [["1"]]

            def index(self, _workload, *, enabled):
                return {"enabled": enabled}

            def explain(self, _workload, *, analyze):
                return b'[{"Plan":{"Node Type":"Result"}}]'

        workload = next(iter(WORKLOADS.values()))
        result, _ = _measure(Fixture(), workload, "ci", 1)
        self.assertFalse(result["equivalent"])
        self.assertEqual(result["stats"]["baseline"]["failures"], {"timeout": 1})
        self.assertEqual(result["samples_not_attempted"], result["planned_samples"] - 1)

    def test_output_is_new_and_parent_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            parent = Path(root)
            folder = parent / "report"
            self.assertEqual(create_output(folder), parent.resolve() / "report")
            with self.assertRaises(FileExistsError):
                create_output(folder)
            with self.assertRaises(ValueError):
                create_output(folder / ".." / "new")

    def test_output_uses_canonical_parent_without_following_final_name(self):
        with tempfile.TemporaryDirectory() as root:
            parent = Path(root).resolve()
            named_path = parent / "alias" / "report"
            with patch.object(Path, "resolve", return_value=parent) as resolve:
                self.assertEqual(create_output(named_path), parent / "report")
                resolve.assert_called_once_with(strict=True)
            self.assertTrue((parent / "report").is_dir())
            self.assertFalse((parent / "alias").exists())

    def test_index_cleanup_failure_retains_all_completed_samples(self):
        class Fixture:
            calls = 0

            def rows(self, _workload):
                return [["1"]]

            def index(self, _workload, *, enabled):
                self.calls += 1
                if self.calls == 5:
                    raise LabError("index cleanup failed")
                return {"enabled": enabled}

            def explain(self, _workload, *, analyze):
                return b'[{"Plan":{"Node Type":"Result"}}]'

        result, plans = _measure(Fixture(), next(iter(WORKLOADS.values())), "ci", 1)
        self.assertEqual(result["failed_or_interrupted"], "index cleanup failed")
        self.assertEqual(result["samples_not_attempted"], 0)
        self.assertEqual(len(result["samples"]), 8)
        self.assertEqual(set(plans), {"baseline", "optimized"})


class CommandTests(unittest.TestCase):
    def test_catalog_lists_three_original_workload_ids_without_database(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch("optimizer_lab.__main__.Lab") as lab:
            self.assertEqual(main(["workloads"]), 0)
            lab.assert_not_called()
        self.assertEqual(set(json.loads(output.getvalue())), {"order-lookup", "segment-orders", "recent-orders"})

    def test_no_remote_or_sql_options(self):
        for arguments in (["doctor", "--host", "example.invalid"], ["explain", "--sql", "SELECT 1"]):
            with self.subTest(arguments=arguments), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
                main(arguments)
            self.assertEqual(exc.exception.code, 2)

    def test_malformed_offline_plan_reports_failure(self):
        with tempfile.TemporaryDirectory() as scratch:
            invalid = Path(scratch) / "input.json"
            invalid.write_text('{"Plan":', encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()), patch("optimizer_lab.__main__.Lab") as lab:
                self.assertEqual(main(["analyze", "--plan", str(invalid)]), 1)
                lab.assert_not_called()

    def test_doctor_fails_without_usable_tools(self):
        with tempfile.TemporaryDirectory() as scratch, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["--pg-bin", scratch, "doctor"]), 1)
