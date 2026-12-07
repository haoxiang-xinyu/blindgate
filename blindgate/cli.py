"""Command-line interface shared by source and installed entry points."""

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from . import __version__
from .merkle import check_receipt
from .vault import read_json, read_key, seal, summarize_for_agent, verify, write_json


EXIT = {"PASS": 0, "FAIL": 1, "STALE": 2, "NOT_RUN": 3}
ERRORS = (OSError, ValueError, KeyError, TypeError, SyntaxError, AttributeError)


def _verify_output_paths(args):
    root = Path(args.workspace).resolve(strict=True)
    inputs = [Path(path).resolve(strict=True) for path in (args.capsule, args.key_file)]
    outputs = []
    for name in (args.out, args.report):
        if name is None:
            outputs.append(None)
            continue
        path = Path(name).resolve()
        if path.is_relative_to(root):
            parts = path.relative_to(root).parts
            if len(parts) < 3 or parts[:2] != (".blindgate", "runs"):
                raise ValueError(f"verify output is inside the hashed workspace: {path}")
        for other in (*inputs, *outputs):
            if other is not None and (path == other or
                                      (path.exists() and other.exists() and path.samefile(other))):
                raise ValueError(f"verify output collides with another destination or input: {path}")
        if any(other is not None and (path.is_relative_to(other) or other.is_relative_to(path))
               for other in outputs):
            raise ValueError(f"verify output destinations cannot contain one another: {path}")
        outputs.append(path)
    return outputs


def _write_verify_output(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".blindgate-", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        write_json(temporary, data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _parser():
    parser = argparse.ArgumentParser(prog="blindgate",
                                     description="Independent verification for coding-agent patches")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command")
    sealer = commands.add_parser("seal", help="authenticate a holdout configuration")
    sealer.add_argument("config")
    sealer.add_argument("--key-file", required=True)
    sealer.add_argument("--out", required=True)

    verifier = commands.add_parser("verify", help="run a sealed holdout against a workspace")
    verifier.add_argument("capsule")
    verifier.add_argument("--workspace", default=".")
    verifier.add_argument("--key-file", required=True)
    verifier.add_argument("--out", help="write the standalone receipt JSON")
    verifier.add_argument("--report", help="write receipt, findings, and holdout evidence")
    verifier.add_argument("--timeout", type=float, default=5)

    receipt = commands.add_parser("check-receipt", help="recompute receipt freshness")
    receipt.add_argument("receipt")
    receipt.add_argument("--workspace", default=".")

    receipt.add_argument("--json", action="store_true", help="include an agent summary in JSON output")

    benchmark = commands.add_parser("benchmark", help="run all synthetic cases")
    benchmark.add_argument("--out", default="dist")
    commands.add_parser("mcp", help="serve MCP over JSON-RPC stdio")
    return parser


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "seal":
            write_json(args.out, seal(read_json(args.config), read_key(args.key_file)))
        elif args.command == "verify":
            receipt_path, report_path = _verify_output_paths(args)
            result = verify(args.workspace, read_json(args.capsule), read_key(args.key_file), args.timeout)
            if receipt_path is not None:
                _write_verify_output(receipt_path, result["receipt"])
            if report_path is not None:
                _write_verify_output(report_path, result)
            print(json.dumps(result if not args.report else result["receipt"]))
            return EXIT[result["receipt"]["verdict"]]
        elif args.command == "check-receipt":
            verdict = check_receipt(read_json(args.receipt), args.workspace)
            if args.json:
                print(json.dumps({"verdict": verdict,
                                  "summary_for_agent": summarize_for_agent(verdict, source="check_receipt")}))
            else:
                print(verdict)
            return EXIT[verdict]
        elif args.command == "benchmark":
            from benchmarks.run_benchmarks import run_benchmarks
            summary = run_benchmarks(args.out)
            totals = summary["totals"]
            count = totals["cases"]
            print(f"Naive buggy passes {totals['naive_buggy_passes']}/{count} | "
                  f"BlindGate catches {totals['blindgate_buggy_catches']}/{count} | "
                  f"Clean passes {totals['blindgate_clean_passes']}/{count} | "
                  f"{summary['evaluation_seconds']:.3f}s evaluation")
            return 0 if summary["passed"] else 1
        elif args.command == "mcp":
            from .mcp_server import serve
            serve(sys.stdin.buffer, sys.stdout.buffer)
        else:
            parser.print_help()
    except ERRORS as error:
        print(f"blindgate: {error}", file=sys.stderr)
        return 3
    return 0
