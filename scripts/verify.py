"""Run repository checks and, by default, a native PostgreSQL smoke benchmark."""

import argparse
import compileall
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def unit_only(suite):
    selected = unittest.TestSuite()
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            selected.addTests(unit_only(item))
        else:
            module = item.id().split(".", 1)[0]
            if module != "test_database" and not module.startswith("test_integration"):
                selected.addTest(item)
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="skip live PostgreSQL verification")
    parser.add_argument("--output", type=Path, help="new directory for the retained smoke benchmark report")
    args = parser.parse_args()
    if args.quick and args.output is not None:
        parser.error("--output requires live verification")
    if args.output is not None:
        args.output = args.output.absolute()
    os.chdir(PROJECT_ROOT)
    sys.path.insert(0, str(PROJECT_ROOT))
    if not all(compileall.compile_dir(path, quiet=1) for path in ("optimizer_lab", "tests", "scripts")):
        return 1
    if not args.quick:
        os.environ["SQL_LAB_REQUIRE_POSTGRES"] = "1"
    suite = unittest.defaultTestLoader.discover("tests")
    if args.quick:
        suite = unit_only(suite)
    if not suite.countTestCases():
        print("No tests discovered.", file=sys.stderr)
        return 1
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped:
        return 1
    if args.quick:
        return 0

    cli = [sys.executable, "-m", "optimizer_lab"]
    subprocess.run([*cli, "doctor"], check=True)
    with tempfile.TemporaryDirectory(prefix="sql-optimizer-verification-") as directory:
        output = args.output or Path(directory) / "smoke"
        subprocess.run(
            [*cli, "benchmark", "--profile", "ci", "--output", output],
            check=True,
        )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
