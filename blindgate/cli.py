"""Command-line interface shared by source and installed entry points."""

import argparse
import json
from pathlib import Path
import sys

from . import __version__
from .merkle import check_receipt
from .studio import render_studio
from .vault import read_json, read_key, seal, verify, write_json


EXIT = {"PASS": 0, "FAIL": 1, "STALE": 2, "NOT_RUN": 3}
ERRORS = (OSError, ValueError, KeyError, TypeError, SyntaxError, AttributeError)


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

    studio = commands.add_parser("studio", help="render a summary or verification report")
    studio.add_argument("report")
    studio.add_argument("--out", default="dist/blindgate-studio.html")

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
            result = verify(args.workspace, read_json(args.capsule), read_key(args.key_file), args.timeout)
            if args.out:
                write_json(args.out, result["receipt"])
            if args.report:
                write_json(args.report, result)
            print(json.dumps(result if not args.report else result["receipt"]))
            return EXIT[result["receipt"]["verdict"]]
        elif args.command == "check-receipt":
            verdict = check_receipt(read_json(args.receipt), args.workspace)
            print(verdict)
            return EXIT[verdict]
        elif args.command == "studio":
            render_studio(read_json(args.report), Path(args.out))
        elif args.command == "benchmark":
            from benchmarks.run_benchmarks import run_benchmarks
            summary = run_benchmarks(args.out)
            totals = summary["totals"]
            count = totals["cases"]
            print(f"Naive buggy passes {totals['naive_buggy_passes']}/{count} | "
                  f"BlindGate catches {totals['blindgate_buggy_catches']}/{count} | "
                  f"Clean passes {totals['blindgate_clean_passes']}/{count} | "
                  f"{summary['elapsed_seconds']:.3f}s")
            return 0 if summary["passed"] else 1
        elif args.command == "mcp":
            from .mcp_server import serve
            serve(sys.stdin, sys.stdout)
        else:
            parser.print_help()
    except ERRORS as error:
        print(f"blindgate: {error}", file=sys.stderr)
        return 3
    return 0
