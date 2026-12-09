"""Command line for the isolated laboratory and offline analyzer."""

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .benchmark import PROFILES, benchmark, create_output
from .database import Lab, LabError
from .plan import normalize, parse_plan, read_plan, render_tree
from .workloads import WORKLOADS


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Analyze PostgreSQL plans and run isolated synthetic index experiments.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--pg-bin", type=Path, help="directory of trusted PostgreSQL 18 tools (live commands)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="start a disposable server and report verified runtime settings")
    fixtures = commands.add_parser("fixtures", help="inspect a disposable synthetic fixture")
    fixtures.add_argument("action", choices=("init", "verify", "reset"))
    workloads = commands.add_parser("workloads", help="list the catalog or describe one reviewed query")
    workloads.add_argument("id", nargs="?", choices=tuple(WORKLOADS))
    analyze = commands.add_parser("analyze", help="interpret a local EXPLAIN JSON file offline")
    analyze.add_argument("--plan", type=Path, required=True)
    analyze.add_argument("--format", choices=("tree", "json"), default="tree")
    explain = commands.add_parser("explain", help="capture an EXPLAIN JSON plan in a fresh fixture")
    explain.add_argument("--workload", choices=tuple(WORKLOADS), required=True)
    explain.add_argument("--variant", choices=("baseline", "optimized"), default="baseline")
    explain.add_argument("--analyze", action="store_true", help="execute the reviewed SELECT and collect real metrics")
    explain.add_argument("--format", choices=("tree", "raw"), default="tree")
    measure = commands.add_parser("benchmark", help="compare equivalent results, plans and timings across index variants")
    measure.add_argument("--workload", choices=tuple(WORKLOADS))
    measure.add_argument("--profile", choices=tuple(PROFILES), default="full")
    measure.add_argument("--output", type=Path, required=True, help="new output directory with an existing parent")
    return parser.parse_args(argv)


def _print_json(value) -> None:
    print(json.dumps(value, ensure_ascii=True, indent=2, allow_nan=False))


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    try:
        if args.command == "analyze":
            plan = read_plan(args.plan)
            if args.format == "json":
                _print_json(normalize(plan))
            else:
                print(render_tree(plan))
            return 0
        if args.command == "workloads":
            if args.id is None:
                _print_json({key: value.description for key, value in WORKLOADS.items()})
            else:
                workload = WORKLOADS[args.id]
                _print_json({"id": workload.id, "description": workload.description, "sql": workload.query,
                             "parameters": workload.parameters, "ordered": workload.ordered,
                             "index": workload.index_sql})
            return 0
        with Lab(args.pg_bin) as lab:
            if args.command == "doctor":
                _print_json({"application": __version__, **lab.metadata})
                return 0
            lab.setup()
            if args.command == "fixtures":
                if args.action == "reset":
                    lab.reset()
                _print_json(lab.verify())
                return 0
            if args.command == "explain":
                workload = WORKLOADS[args.workload]
                lab.index(workload, enabled=args.variant == "optimized")
                raw = lab.explain(workload, analyze=args.analyze)
                plan = parse_plan(raw)
                if args.format == "raw":
                    sys.stdout.buffer.write(raw)
                else:
                    print(render_tree(plan))
                return 0
            workloads = [WORKLOADS[args.workload]] if args.workload else list(WORKLOADS.values())
            output = create_output(args.output)
            report = benchmark(lab, workloads, args.profile, output)
        print(f"Benchmark evidence saved to {output}")
        if any(result["failed_or_interrupted"] for result in report["workloads"]):
            print("A workload failed or was interrupted. Failure details are in benchmark.json.", file=sys.stderr)
            return 130 if any(result["failed_or_interrupted"] == "interrupted" for result in report["workloads"]) else 1
    except (LabError, ValueError, OSError) as exc:
        print(f"optimizer_lab: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("optimizer_lab: interrupted", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
