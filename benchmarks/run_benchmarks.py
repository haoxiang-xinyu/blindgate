"""Run the visible suites and the independent verifier on each candidate."""

from pathlib import Path
import subprocess
import sys
from time import perf_counter

from blindgate.studio import render_studio
from blindgate.vault import read_json, seal, verify, write_json


CASES = ("b01_lineage_invalidation", "b02_pot_conservation",
         "b03_channel_dedup", "b04_assertion_tamper")
DEMO_KEY = b"blindgate-public-synthetic-benchmark-key"


def _run_visible(workspace):
    result = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover",
                             "-p", "test_visible.py"], cwd=workspace,
                            capture_output=True, timeout=5)
    return {"passed": result.returncode == 0,
            "log": result.stderr.decode("utf-8", errors="replace").strip()}


def run_benchmarks(out):
    started = perf_counter()
    root = Path(__file__).resolve().parent
    results = []
    for case_id in CASES:
        case = root / case_id
        config = read_json(case / "capsule.json")
        title = config.pop("title")
        context = config.pop("context")
        expected = config.pop("expected_codes")
        config["baseline_tests"] = {"test_visible.py": (case / "test_visible.py").read_text(encoding="utf-8")}
        capsule = seal(config, DEMO_KEY)
        result = {"id": case_id, "title": title, "context": context, "expected_codes": expected}
        for label, name in (("buggy", "buggy_agent_patch"), ("clean", "clean_fix_patch")):
            workspace = case / name
            result[label] = {"naive": _run_visible(workspace),
                             **verify(workspace, capsule, DEMO_KEY)}
        results.append(result)
    totals = {
        "cases": len(results),
        "naive_buggy_passes": sum(case["buggy"]["naive"]["passed"] for case in results),
        "blindgate_buggy_catches": sum(case["buggy"]["receipt"]["verdict"] == "FAIL" for case in results),
        "blindgate_clean_passes": sum(case["clean"]["receipt"]["verdict"] == "PASS" for case in results),
    }
    passed = all(value == len(CASES) for value in totals.values()) and all(
        case["buggy"]["receipt"]["reason_codes"] == sorted(case["expected_codes"])
        and case["clean"]["naive"]["passed"] for case in results)
    summary = {"schema_version": 1, "totals": totals, "cases": results,
               "elapsed_seconds": round(perf_counter() - started, 6)}
    out = Path(out)
    render_studio(summary, out / "blindgate-studio.html")
    summary["elapsed_seconds"] = round(perf_counter() - started, 6)
    summary["passed"] = passed and summary["elapsed_seconds"] < 3
    write_json(out / "benchmark-summary.json", summary)
    return summary
