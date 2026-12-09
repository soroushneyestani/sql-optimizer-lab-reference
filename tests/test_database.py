import concurrent.futures
import dataclasses
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from optimizer_lab.database import Lab, LabError, LabUnavailable, QueryError, _initdb_failure, find_pg_bin
from optimizer_lab.workloads import WORKLOADS


class DatabaseBoundaryTests(unittest.TestCase):
    def test_scale_is_bounded_before_native_work(self):
        for value in (0, 5, True, 1.0, "1"):
            with self.subTest(value=value), self.assertRaisesRegex(LabError, "scale"):
                Lab(scale=value)

    def test_rejects_missing_explicit_native_toolchain(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(LabUnavailable):
                find_pg_bin(Path(empty))

    def test_rejects_external_database_environment_before_native_work(self):
        with patch("optimizer_lab.database.find_pg_bin", return_value=Path(".")):
            with patch.dict(os.environ, {"PGHOST": "192.0.2.1"}):
                with patch("optimizer_lab.database._process") as native_process:
                    with self.assertRaisesRegex(LabError, "PG\\*"):
                        with Lab():
                            self.fail("An inherited libpq address must prevent startup.")
                    native_process.assert_not_called()

    def test_wrong_version_and_low_disk_stop_before_cluster_allocation(self):
        native_version = subprocess.CompletedProcess("postgres", 0, "postgres (PostgreSQL) 19.0")
        with patch("optimizer_lab.database.find_pg_bin", return_value=Path(".")):
            with patch("optimizer_lab.database._process", return_value=native_version):
                with patch("optimizer_lab.database.tempfile.mkdtemp") as allocate:
                    with self.assertRaisesRegex(LabUnavailable, "major version 18"):
                        with Lab():
                            self.fail("A foreign PostgreSQL major must prevent startup.")
                    allocate.assert_not_called()
            native_version.stdout = "postgres (PostgreSQL) 18.7"
            with patch("optimizer_lab.database._process", return_value=native_version):
                usage = type("Usage", (), {"free": 1})
                with patch("optimizer_lab.database.shutil.disk_usage", return_value=usage):
                    with patch("optimizer_lab.database.tempfile.mkdtemp") as allocate:
                        with self.assertRaisesRegex(LabError, "Insufficient free space"):
                            with Lab():
                                self.fail("Insufficient disk space must prevent startup.")
                        allocate.assert_not_called()

    def test_initialization_diagnostics_remove_local_paths_and_credentials(self):
        with tempfile.TemporaryDirectory() as scratch:
            parent = Path(scratch)
            directory = parent / "cluster"
            binary = parent / "bin" / "initdb"
            credential = "a" * 64
            native = f'initdb: error: could not read "{directory}" (Access denied) {credential}\n'
            detail = _initdb_failure(native.encode(), binary, ("-D", str(directory)))
            self.assertIn("Access denied", detail)
            self.assertIn("<local path>", detail)
            self.assertNotIn(str(parent), detail)
            self.assertNotIn(credential, detail)


class NativeDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.lab = Lab()
        except LabUnavailable as error:
            if os.environ.get("SQL_LAB_REQUIRE_POSTGRES") == "1":
                raise
            raise unittest.SkipTest(str(error)) from error
        cls.lab.__enter__()
        cls.addClassCleanup(cls.lab.close)
        cls.fixture = cls.lab.setup()

    def test_isolated_listener_and_least_privilege(self):
        reader = self.lab._analysis_runner
        owner = self.lab._fixture_owner
        self.assertEqual(reader.execute("SHOW listen_addresses"), [["127.0.0.1"]])
        self.assertEqual(reader.execute("SHOW transaction_read_only"), [["on"]])
        self.assertEqual(reader.execute(
            "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole FROM pg_roles "
            "WHERE rolname = current_user"
        ), [["t", "f", "f", "f"]])
        self.assertEqual(owner.execute(
            "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole FROM pg_roles "
            "WHERE rolname = current_user"
        ), [["t", "f", "f", "f"]])
        self.assertEqual(reader.execute(
            "SELECT rolcanlogin FROM pg_roles WHERE rolname = 'optimizer_bootstrap'"
        ), [["f"]])
        with self.assertRaises(QueryError) as readonly:
            reader.execute("DELETE FROM optimizer_data.orders WHERE false")
        self.assertEqual(readonly.exception.sqlstate, "25006")
        reader.execute("BEGIN READ WRITE")
        try:
            with self.assertRaises(QueryError) as forbidden:
                reader.execute("DELETE FROM optimizer_data.orders WHERE false")
            self.assertEqual(forbidden.exception.sqlstate, "42501")
        finally:
            reader.execute("ROLLBACK")

    def test_fixture_counts_checksum_idempotence_and_safe_reset(self):
        self.assertEqual(self.fixture["row_counts"], {"accounts": 2_000, "orders": 100_000})
        self.assertEqual(self.fixture["orders_with_null_note"], 25_000)
        self.assertRegex(self.fixture["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(self.lab.setup(), self.fixture)
        self.assertEqual(self.lab.reset(), self.fixture)

    def test_each_workload_executes_and_returns_equivalent_results(self):
        for key, workload in WORKLOADS.items():
            with self.subTest(workload=key):
                self.lab.index(workload, False)
                try:
                    baseline = self.lab.rows(workload)
                    self.assertTrue(baseline, key)
                    baseline_plan = json.loads(self.lab.explain(workload))[0]
                    self.assertIn("Execution Time", baseline_plan)
                    self.assertIn("Shared Hit Blocks", baseline_plan["Plan"])
                    self.assertNotIn("Execution Time", json.loads(self.lab.explain(workload, analyze=False))[0])
                    record = self.lab.index(workload, True)
                    self.assertTrue(record["enabled"])
                    self.assertGreater(record["bytes"], 0)
                    self.assertEqual(self.lab.index(workload, True), record)
                    tuned = self.lab.rows(workload)
                    tuned_plan = json.loads(self.lab.explain(workload))[0]
                    self.assertIn("Execution Time", tuned_plan)
                    if workload.ordered:
                        self.assertEqual(baseline, tuned)
                    else:
                        self.assertCountEqual([tuple(row) for row in baseline], [tuple(row) for row in tuned])
                finally:
                    self.assertFalse(self.lab.index(workload, False)["enabled"])

    def test_unreviewed_sql_and_index_rejected_before_execution(self):
        altered = dataclasses.replace(WORKLOADS["order-lookup"], query="SELECT pg_sleep(10)")
        for function in (self.lab.rows, self.lab.explain, lambda item: self.lab.index(item, True)):
            with self.subTest(function=function), self.assertRaisesRegex(LabError, "reviewed workload"):
                function(altered)

    def test_statement_timeout_and_recoverable_connection(self):
        reader = self.lab._analysis_runner
        reader.execute("BEGIN")
        try:
            reader.execute("SET LOCAL statement_timeout = '80ms'")
            with self.assertRaises(QueryError) as timeout:
                reader.execute("SELECT pg_sleep(2)")
            self.assertEqual(timeout.exception.sqlstate, "57014")
        finally:
            reader.execute("ROLLBACK")
        self.assertEqual(reader.execute("SELECT 1"), [["1"]])

    def test_native_query_cancellation_and_connection_reuse(self):
        reader = self.lab._analysis_runner
        owner = self.lab._fixture_owner
        query = (
            "WITH guard AS MATERIALIZED (SELECT pg_advisory_xact_lock(82345)) "
            "SELECT pg_sleep(4) FROM guard"
        )
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(reader.execute, query)
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                if owner.execute(
                    "SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND objid = 82345)"
                ) == [["t"]]:
                    break
                time.sleep(0.01)
            else:
                self.fail("The pending cancellation fixture never reached PostgreSQL.")
            reader.cancel()
            with self.assertRaises(QueryError) as cancelled:
                future.result(timeout=2)
            self.assertEqual(cancelled.exception.sqlstate, "57014")
        self.assertEqual(reader.execute("SELECT 1"), [["1"]])

    def test_closes_and_removes_its_own_cluster_when_interrupted(self):
        class SimulatedInterruption(Exception):
            pass

        with self.assertRaises(SimulatedInterruption):
            with Lab() as temporary:
                directory = temporary._workspace
                self.assertTrue((directory / "cluster" / "postmaster.pid").exists())
                raise SimulatedInterruption
        self.assertFalse(directory.exists())
        with self.assertRaisesRegex(LabError, "Open the owned lab"):
            temporary.rows(WORKLOADS["order-lookup"])


if __name__ == "__main__":
    unittest.main()
