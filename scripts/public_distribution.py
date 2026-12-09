"""Verify installable Python distributions from an exact, trusted source ZIP."""

import argparse
import email.policy
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath

from package_source import WINDOWS_DEVICES

NAME = "sql-optimizer-lab"
VERSION = "0.1.0"
SOURCE_DATE_EPOCH = 946684800
LOCK = "requirements-build.txt"
LICENSE_FILES = ("LICENSE", "THIRD_PARTY_NOTICES.md")
EXPECTED_COUNTS = {"accounts": 2000, "orders": 100000}
EXPECTED_SEED = 28121
EXPECTED_WORKLOADS = {"order-lookup", "segment-orders", "recent-orders"}

TEST_RUNNER = """
import json
import os
import sys
import unittest

os.environ['SQL_LAB_REQUIRE_POSTGRES'] = '1'
suite = unittest.defaultTestLoader.discover('tests')
outcome = unittest.TextTestRunner(verbosity=2).run(suite)
result = {'total': outcome.testsRun, 'failures': len(outcome.failures),
          'errors': len(outcome.errors), 'skipped': len(outcome.skipped)}
result['passed'] = result['total'] - sum(result[key] for key in ('failures', 'errors', 'skipped'))
print(json.dumps(result))
sys.exit(not (outcome.wasSuccessful() and outcome.testsRun and not outcome.skipped))
"""

METADATA_CHECK = """
import importlib.metadata
import json
import sys
from pathlib import Path
import optimizer_lab

location = Path(optimizer_lab.__file__).resolve()
prefix = Path(sys.prefix).resolve()
if sys.prefix == sys.base_prefix or not location.is_relative_to(prefix):
    sys.exit('CLI module is outside its fresh virtual environment')
distribution = importlib.metadata.distribution('sql-optimizer-lab')
if distribution.requires or not any(e.name == 'sql-optimizer-lab'
        and e.group == 'console_scripts' and e.value == 'optimizer_lab.__main__:main'
        for e in distribution.entry_points):
    sys.exit('Unexpected installed package metadata')
print(json.dumps({'module_from_virtualenv': True, 'version': distribution.version,
                  'module_version': optimizer_lab.__version__, 'requires_dist': []}))
"""

WINDOWS_SCRATCH_ACCESS = """
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from optimizer_lab.database import _allow_windows_server_user

_allow_windows_server_user(Path(sys.argv[2]))
"""


def archive_name(name: str, seen: dict[str, str]) -> PurePosixPath:
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or path.as_posix() != name or any(
        part.casefold() in {"..", ".git", ".env", ".venv", "__pycache__"}
        or part.rstrip(" .") != part
        or WINDOWS_DEVICES.match(part)
        or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
        for part in path.parts
    ):
        raise ValueError(f"Unsafe or nonportable distribution member: {name!r}")
    for component in (path, *path.parents):
        spelling = component.as_posix()
        if seen.setdefault(spelling.casefold(), spelling) != spelling:
            raise ValueError(f"Case-insensitive distribution path collision: {name!r}")
    return path


def extract_source(archive: Path, source: Path) -> None:
    source.mkdir()
    with zipfile.ZipFile(archive) as zipped:
        members = zipped.infolist()
        if len(members) > 1024 or sum(member.file_size for member in members) > 16 * 1024 * 1024:
            raise ValueError("Source archive exceeds the expected lab size")
        seen: dict[str, str] = {}
        for member in members:
            path = archive_name(member.filename, seen)
            if member.create_system != 3 or not stat.S_ISREG(member.external_attr >> 16):
                raise ValueError(f"Source archive member must be a regular file: {member.filename!r}")
            target = source.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with zipped.open(member) as original, target.open("xb") as destination:
                shutil.copyfileobj(original, destination)
            os.utime(target, (SOURCE_DATE_EPOCH, SOURCE_DATE_EPOCH))


def artifact(path: Path) -> dict:
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    return {"file": path.name, "bytes": path.stat().st_size, "sha256": digest}


def run(command, *, cwd: Path, env: dict[str, str], expected: int = 0) -> str:
    result = subprocess.run(command, cwd=cwd, env=env, encoding="utf-8", errors="replace",
                            capture_output=True, timeout=360, check=False)
    if result.returncode != expected:
        print(result.stdout, end="", file=sys.stderr)
        print(result.stderr, end="", file=sys.stderr)
        raise RuntimeError(f"{Path(command[0]).name} exited with {result.returncode}, expected {expected}")
    return result.stdout


def make_venv(path: Path, env: dict[str, str]) -> Path:
    run([sys.executable, "-I", "-m", "venv", path], cwd=path.parent, env=env)
    return path / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def pip(python: Path, *args, cwd: Path, env: dict[str, str]) -> str:
    return run([python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check", "--no-cache-dir", *args],
               cwd=cwd, env=env)


def install_pins(python: Path, lock: Path, wheels: Path, cwd: Path, env: dict[str, str]) -> None:
    pip(python, "install", "--require-hashes", "--only-binary=:all:", "--no-index",
        "--find-links", wheels, "-r", lock, cwd=cwd, env=env)


def check_metadata(metadata: bytes) -> None:
    parsed = BytesParser(policy=email.policy.default).parsebytes(metadata)
    if (parsed["Name"], parsed["Version"], parsed["License-Expression"], parsed["Requires-Python"]) != (
        NAME, VERSION, "MIT", "<3.14,>=3.13"
    ) or parsed.get_all("Requires-Dist"):
        raise ValueError("Distribution metadata or declared runtime dependencies differ from the product contract")


def validate_build(source: Path, wheel: Path, sdist: Path) -> dict:
    packaged_code = sorted((source / "optimizer_lab").rglob("*.py"))
    sql_files = sorted((source / "optimizer_lab/sql").glob("*.sql"))
    if not packaged_code or not sql_files:
        raise ValueError("Expected Python source and reviewed SQL resources")
    inventory = {file.relative_to(source).as_posix(): file.read_bytes() for file in packaged_code + sql_files}
    wheel_info = f"sql_optimizer_lab-{VERSION}.dist-info"
    with zipfile.ZipFile(wheel) as zipped:
        names = zipped.namelist()
        seen: dict[str, str] = {}
        for name in names:
            archive_name(name, seen)
        if len(names) != len(set(names)) or zipped.testzip() is not None:
            raise ValueError("Wheel contains duplicate or corrupt members")
        if set(name for name in names if not name.startswith(wheel_info + "/")) != set(inventory):
            raise ValueError("Wheel Python and SQL inventory differs from the source")
        wheel_tags = zipped.read(f"{wheel_info}/WHEEL").decode("utf-8").splitlines()
        if "Tag: py3-none-any" not in wheel_tags or "Root-Is-Purelib: true" not in wheel_tags:
            raise ValueError("Expected a pure Python wheel")
        check_metadata(zipped.read(f"{wheel_info}/METADATA"))
        for name, data in inventory.items():
            if zipped.read(name) != data:
                raise ValueError(f"Wheel member differs from exact source: {name}")
        for name in LICENSE_FILES:
            if zipped.read(f"{wheel_info}/licenses/{name}") != (source / name).read_bytes():
                raise ValueError(f"Wheel license file differs from source: {name}")

    prefix = f"sql_optimizer_lab-{VERSION}/"
    inventory.update({name: (source / name).read_bytes()
                      for name in ("pyproject.toml", "README.md", LOCK, *LICENSE_FILES)})
    with tarfile.open(sdist, "r:gz") as packed:
        names = packed.getnames()
        seen = {}
        for member in packed.getmembers():
            path = archive_name(member.name, seen)
            if path.parts[0] != prefix.rstrip("/") or not (member.isfile() or member.isdir()):
                raise ValueError(f"Unexpected source-distribution member: {member.name}")
        if len(names) != len(set(names)):
            raise ValueError("Source distribution contains duplicate members")
        metadata = packed.extractfile(prefix + "PKG-INFO")
        if not metadata:
            raise ValueError("Source distribution metadata missing")
        with metadata:
            check_metadata(metadata.read())
        for name, data in inventory.items():
            entry = packed.extractfile(prefix + name)
            if entry is None:
                raise ValueError(f"Source distribution file missing: {name}")
            with entry:
                if entry.read() != data:
                    raise ValueError(f"Source distribution file differs from exact source: {name}")
    return {"wheel_entries": len(zipped.namelist()), "sdist_entries": len(names), "sql_files": len(sql_files)}


def check_install(distribution: Path, label: str, source: Path, scratch: Path, output: Path, wheels: Path,
                  env: dict[str, str], *, live: bool) -> dict:
    python = make_venv(scratch / f"venv-{label}", env)
    cli = python.with_name(NAME + (".exe" if os.name == "nt" else ""))
    runtime = scratch / f"outside-{label}"
    runtime.mkdir()
    if label != "wheel":
        # Source inputs need the pinned PEP 517 backend to build their installable wheel.
        install_pins(python, source / LOCK, wheels, runtime, env)
    pip(python, "install", "--no-index", "--no-deps", "--no-build-isolation", distribution, cwd=runtime, env=env)
    pip(python, "check", cwd=runtime, env=env)
    installed = json.loads(run([python, "-I", "-c", METADATA_CHECK], cwd=runtime, env=env))
    offline = {**env, "SQL_LAB_PG_BIN": str(runtime / "absent-postgresql")}
    version = run([cli, "--version"], cwd=runtime, env=offline).strip()
    help_text = run([cli, "--help"], cwd=runtime, env=offline)
    if installed["version"] != VERSION or installed["module_version"] != VERSION or version != VERSION:
        raise ValueError("Installed module and command version differ from the release")
    if any(command not in help_text for command in ("analyze", "benchmark", "workloads")):
        raise ValueError("Installed --help omits commands")
    malformed = runtime / "malformed.json"
    malformed.write_text('{"Plan":', encoding="utf-8")
    plan = source / "tests/plans/nested-parallel.json"
    normalized = json.loads(run([cli, "analyze", "--plan", plan, "--format", "json"], cwd=runtime, env=offline))
    if normalized["plan"]["node_type"] != "Gather":
        raise ValueError("Installed CLI failed to parse the expected offline plan tree")
    run([cli, "analyze", "--plan", malformed], cwd=runtime, env=offline, expected=1)
    run([cli, "benchmark", "--output", runtime / "invalid-target", "--host", "example.invalid"],
        cwd=runtime, env=offline, expected=2)
    run([cli, "explain", "--workload", "order-lookup", "--sql", "SELECT 1"], cwd=runtime, env=offline, expected=2)
    installed.update({"help": True, "offline_plan": True, "invalid_plan_exit": 1, "invalid_cli_exit": 2,
                      "pip_check": True, "native": live})
    if live:
        shutil.copytree(source / "tests", runtime / "tests")
        installed["tests"] = json.loads(run([python, "-I", "-c", TEST_RUNNER], cwd=runtime, env=env))
        print(f"{label}: native suite {installed['tests']}", flush=True)
        benchmark = output / f"benchmark-{label}"
        run([cli, "benchmark", "--profile", "ci", "--output", benchmark], cwd=runtime, env=env)
        report = json.loads((benchmark / "benchmark.json").read_text(encoding="utf-8"))
        if (report["fixture"]["row_counts"] != EXPECTED_COUNTS or report["fixture"]["seed"] != EXPECTED_SEED
                or {trial["id"] for trial in report["workloads"]} != EXPECTED_WORKLOADS):
            raise ValueError("Installed CLI smoke did not use the expected isolated synthetic fixture and workloads")
        samples = [sample for trial in report["workloads"] for sample in trial["samples"]]
        if len(samples) != 24 or any(sample["status"] != "ok" for sample in samples) or any(
            not trial["equivalent"] for trial in report["workloads"]
        ):
            raise ValueError("Installed CLI smoke had failed queries or unequal results")
        database = report["environment"]["database"]
        installed.update({"smoke_samples": len(samples), "fixture_sha256": report["fixture"]["sha256"],
                          "fixture_rows": EXPECTED_COUNTS, "seed": EXPECTED_SEED,
                          "postgresql": database["server_version"], "libpq": database["libpq_version_num"]})
    print(f"{label}: installed entry point and offline smoke passed", flush=True)
    return installed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-zip", type=Path, required=True, help="exact, verified source archive")
    parser.add_argument("--output", type=Path, required=True, help="new evidence and distribution directory")
    parser.add_argument("--offline-only", action="store_true", help="skip PostgreSQL integration, for package checks only")
    args = parser.parse_args()
    try:
        archive = args.source_zip.resolve(strict=True)
        output = args.output.resolve()
        output.mkdir(parents=True, exist_ok=False)
        # Disable user/site pip settings and inherited Python paths. The only network source is official PyPI.
        env = {key: value for key, value in os.environ.items()
               if key.upper() not in {"PYTHONHOME", "PYTHONPATH"} and not key.upper().startswith(("PIP_", "PG"))}
        env.update({"PIP_CONFIG_FILE": os.devnull, "PYTHONUTF8": "1", "SOURCE_DATE_EPOCH": str(SOURCE_DATE_EPOCH)})
        # Setuptools substitutes braces in Windows paths. The controlled build scratch directory
        # also keeps backend subdirectories independent of OS-level temporary-directory aliases.
        with tempfile.TemporaryDirectory(dir=output.parent, prefix=".pkg-") as temporary:
            scratch = Path(temporary).resolve()
            source = scratch / "source"
            extract_source(archive, source)
            if os.name == "nt" and not args.offline_only:
                # The native server drops administrator rights. Only the creating user gets access to the
                # temporary verifier tree so the restricted token can use its working directory and TEMP.
                run([sys.executable, "-I", "-c", WINDOWS_SCRATCH_ACCESS, source, scratch], cwd=output.parent, env=env)
            transient = scratch / "tmp"
            transient.mkdir()
            env.update({key: str(transient) for key in ("TEMP", "TMP", "TMPDIR")})
            builder = make_venv(scratch / "build", env)
            wheels = scratch / "wheels"
            lock = source / LOCK
            pip(builder, "download", "--require-hashes", "--only-binary=:all:", "--index-url",
                "https://pypi.org/simple", "--dest", wheels, "-r", lock, cwd=scratch, env=env)
            install_pins(builder, lock, wheels, scratch, env)
            pip(builder, "check", cwd=scratch, env=env)
            run([builder, "-I", "-m", "build", "--no-isolation", "--outdir", output, source], cwd=scratch, env=env)
            wheel = output / f"sql_optimizer_lab-{VERSION}-py3-none-any.whl"
            sdist = output / f"sql_optimizer_lab-{VERSION}.tar.gz"
            inventory = validate_build(source, wheel, sdist)
            installs = {}
            for label, path in (("source", archive), ("wheel", wheel), ("sdist", sdist)):
                installs[label] = check_install(path, label, source, scratch, output, wheels, env,
                                                live=not args.offline_only and label != "sdist")
            report = {"schema_version": 1, "python": platform.python_version(), "platform": platform.system(),
                      "source_date_epoch": SOURCE_DATE_EPOCH, "source_archive": artifact(archive),
                      "build_lock": artifact(lock), "inventory": inventory,
                      "distributions": [artifact(wheel), artifact(sdist)], "installed_checks": installs}
        (output / "python-distribution.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, zipfile.BadZipFile, tarfile.TarError) as error:
        parser.exit(1, f"Python distribution verification failed: {error}\n")


if __name__ == "__main__":
    main()
