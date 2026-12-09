"""Balanced measurements with exact result checks and reviewable raw samples."""

import csv
import hashlib
import json
import math
import os
import platform
import time
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from . import __version__
from .database import LabError
from .plan import compare, normalize, parse_plan, render_tree

PROFILES = {
    "ci": (("baseline", "optimized", "optimized", "baseline"), 2, 2),
    "full": (("baseline", "optimized", "optimized", "baseline",
              "optimized", "baseline", "baseline", "optimized"), 4, 10),
}


def percentile(samples: list[int], probability: float) -> int:
    """Return the nearest rank for positive nanosecond samples."""
    if not samples or any(type(sample) is not int or sample <= 0 for sample in samples):
        raise ValueError("latency samples must be positive integer nanoseconds")
    if not 0 < probability <= 1:
        raise ValueError("probability must be in (0, 1]")
    rank = math.ceil(len(samples) * Decimal(str(probability)))
    return sorted(samples)[rank - 1]


def canonical_rows(rows, ordered: bool) -> tuple[str, ...]:
    encoded = tuple(json.dumps(row, ensure_ascii=True, separators=(",", ":"), allow_nan=False) for row in rows)
    return encoded if ordered else tuple(sorted(encoded))


def create_output(path: Path) -> Path:
    """Reserve one explicit new directory under a resolved local parent."""
    if ".." in path.parts or path.anchor == "" and path.name in ("", "."):
        raise ValueError("output must name a new directory without parent traversal")
    requested = path.absolute()
    if requested.anchor.startswith(("\\\\", "//")):
        raise ValueError("output must use a local directory")
    parent = requested.parent.resolve(strict=True)
    if parent.anchor.startswith(("\\\\", "//")):
        raise ValueError("output must use a local directory")
    output = parent / requested.name
    output.mkdir(mode=0o700, exist_ok=False)
    return output


def _write(path: Path, data: bytes) -> dict:
    with path.open("xb") as output:
        output.write(data)
    return {"file": path.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def _json(data) -> bytes:
    return (json.dumps(data, ensure_ascii=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _summarize(samples: list[dict], resolution_ns: int) -> dict:
    stats = {}
    for variant in ("baseline", "optimized"):
        observed = [sample["elapsed_ns"] for sample in samples
                    if sample["variant"] == variant and sample["status"] == "ok"]
        failures = Counter(sample["status"] for sample in samples
                           if sample["variant"] == variant and sample["status"] != "ok")
        stats[variant] = {"samples": len(observed), "failures": dict(failures),
                          "p50_ns": percentile(observed, 0.50) if observed else None,
                          "p95_ns": percentile(observed, 0.95) if observed else None}
    stats["change"] = {}
    for metric in ("p50_ns", "p95_ns"):
        old, new = (stats[variant][metric] for variant in ("baseline", "optimized"))
        if old is not None and new is not None:
            stats["change"][metric] = {
                "optimized_minus_baseline_ns": new - old,
                "baseline_over_optimized": old / new if min(new, old) > resolution_ns else None,
            }
    return stats


def _measure(lab, workload, profile: str, resolution_ns: int) -> tuple[dict, dict]:
    order, warmups, repetitions = PROFILES[profile]
    plans, indexes = {}, {}
    samples = []
    expected = None
    error = None
    try:
        for block, variant in enumerate(order, 1):
            indexes[variant] = lab.index(workload, enabled=variant == "optimized")
            for _ in range(warmups):
                current = canonical_rows(lab.rows(workload), workload.ordered)
                if expected is None:
                    expected = current
                if current != expected:
                    raise ValueError("warm-up returned a different result set")
            if variant not in plans:
                plans[variant] = parse_plan(lab.explain(workload, analyze=True))
            for iteration in range(1, repetitions + 1):
                sample = {"block": block, "variant": variant, "iteration": iteration,
                          "status": "interrupted", "elapsed_ns": None}
                samples.append(sample)
                start = time.perf_counter_ns()
                try:
                    rows = lab.rows(workload)
                    elapsed = time.perf_counter_ns() - start
                    sample["elapsed_ns"] = elapsed
                    if canonical_rows(rows, workload.ordered) != expected:
                        raise ValueError("measurement returned a different result set")
                    if elapsed <= 0:
                        raise ValueError("measurement was below the timer resolution")
                except (LabError, ValueError, KeyboardInterrupt) as exc:
                    sample["status"] = ("interrupted" if isinstance(exc, KeyboardInterrupt)
                                        else "timeout_or_cancelled" if getattr(exc, "sqlstate", None) == "57014"
                                        else "timeout" if "timeout" in str(exc).casefold()
                                        else "failed")
                    raise
                sample["status"] = "ok"
        lab.index(workload, enabled=False)
    except (LabError, ValueError, KeyboardInterrupt) as exc:
        error = "interrupted" if isinstance(exc, KeyboardInterrupt) else str(exc)
    stats = _summarize(samples, resolution_ns)
    result = {
        "id": workload.id, "description": workload.description,
        "sql": workload.query, "parameters": workload.parameters, "index_ddl": workload.index_sql,
        "ordered": workload.ordered, "index_catalog": indexes,
        "order": order, "warmups_per_block": warmups, "repetitions_per_block": repetitions,
        "failed_or_interrupted": error, "planned_samples": len(order) * repetitions,
        "samples_not_attempted": len(order) * repetitions - len(samples),
        "equivalent": error is None,
        "reference_row_count": None if expected is None else len(expected),
        "reference_rows_sha256": None if expected is None else hashlib.sha256(_json(expected)).hexdigest(),
        "stats": stats, "samples": samples,
        "plan_comparison": compare(plans["baseline"], plans["optimized"]) if len(plans) == 2 else None,
    }
    return result, plans


def _markdown(report: dict, all_plans: dict) -> str:
    lines = ["# SQL Query Optimizer Lab benchmark", "", f"Run {report['run_id']} ({report['profile']}).",
             "", "Each sample times a normal SELECT and full result retrieval and decoding over loopback. "
             "The result comparison runs outside the timer. Plans are captured separately with profiling enabled. "
             "Times are warmed measurements from this environment. Index creation, maintenance, concurrency and cold-cache "
             "behavior are outside the latency sample.", "",
             "The JSON export contains the environment, exact SQL, fixture fingerprint, normalized plans and raw samples."]
    for result in report["workloads"]:
        lines += ["", f"## {result['id']}", "", result["description"], "",
                  "| Variant | Samples | Failed samples | p50 (ms) | p95 (ms) | EXPLAIN execution (ms) |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for variant in ("baseline", "optimized"):
            stats = result["stats"][variant]
            observed = all_plans[result["id"]].get(variant)
            execution = observed.execution_ms if observed else None
            p50, p95 = ("—" if stats[key] is None else f"{stats[key] / 1e6:.6f}" for key in ("p50_ns", "p95_ns"))
            lines.append(f"| {variant} | {stats['samples']} | {sum(stats['failures'].values())} | "
                         f"{p50} | {p95} | {execution if execution is not None else '—'} |")
        if result["failed_or_interrupted"]:
            lines += ["", f"Experiment incomplete. {result['samples_not_attempted']} samples were not attempted. "
                      "See benchmark.json for failure details."]
        else:
            old = result["stats"]["baseline"]
            new = result["stats"]["optimized"]
            conclusions = [f"{metric} {'fell' if new[key] < old[key] else 'rose' if new[key] > old[key] else 'was unchanged'}"
                           for metric, key in (("p50", "p50_ns"), ("p95", "p95_ns"))]
            lines += ["", f"All results matched ({result['reference_row_count']} rows per query). "
                      f"In the optimized variant, {conclusions[0]} and {conclusions[1]}. "
                      f"The added index occupies {result['index_catalog']['optimized']['bytes']} bytes."]
        for variant, plan in all_plans[result["id"]].items():
            lines += ["", f"### {variant.capitalize()} plan", "", "```text", render_tree(plan), "```"]
    return "\n".join(lines) + "\n"


def benchmark(lab, workloads: list, profile: str, output: Path) -> dict:
    resolution_ns = math.ceil(time.get_clock_info("perf_counter").resolution * 1e9)
    report = {
        "schema_version": 1, "application_version": __version__, "run_id": uuid4().hex,
        "started_at_utc": _utc(), "profile": profile, "environment": {
            "os": platform.platform(), "architecture": platform.machine(), "processor": platform.processor() or None,
            "logical_cpu_count": os.cpu_count(), "python": platform.python_version(), "database": lab.metadata,
        },
        "measurement": {"clock": "time.perf_counter_ns", "clock_resolution_ns": resolution_ns,
                        "percentile": "nearest rank", "concurrent_selects": 1,
                        "cache": "warm-ups per block, buffers and OS cache not flushed",
                        "latency": "client SELECT and full result retrieval and decoding over loopback"},
        "fixture": lab.verify(), "workloads": [],
    }
    all_plans = {}
    for workload in workloads:
        result, plans = _measure(lab, workload, profile, resolution_ns)
        all_plans[workload.id] = plans
        result["explain"] = {}
        for variant, plan in plans.items():
            artifact = _write(output / f"{workload.id}-{variant}.plan.json", plan.raw)
            result["explain"][variant] = {"raw": artifact, "normalized": normalize(plan)}
        report["workloads"].append(result)
        if result["failed_or_interrupted"]:
            break
    report["finished_at_utc"] = _utc()
    report["unattempted_workloads"] = [workload.id for workload in workloads if workload.id not in all_plans]
    with (output / "samples.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["workload", "variant", "block", "iteration", "status", "elapsed_ns"],
                                lineterminator="\n")
        writer.writeheader()
        for result in report["workloads"]:
            writer.writerows({"workload": result["id"], **sample} for sample in result["samples"])
    _write(output / "benchmark.json", _json(report))
    _write(output / "REPORT.md", _markdown(report, all_plans).encode("utf-8"))
    return report
