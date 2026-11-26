"""Unit, command-line, benchmark, and stdio protocol coverage."""

import ast
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from blindgate.merkle import capture_workspace, check_receipt
from blindgate.oracles import conservation_oracle, metamorphic_oracle, perturb
from blindgate.studio import render_studio
from blindgate.tamper import tamper_oracle
from blindgate.vault import open_capsule, read_json, seal, verify, write_json


ROOT = Path(__file__).resolve().parents[1]
KEY = b"synthetic-unit-test-key-000000000000"
CONFIG = {"target": "solution:solve", "cases": [
    {"id": "holdout", "input": {"batch": []},
     "checks": {"total_conservation": 0, "bucket_conservation": {}}}]}
SOLUTION = 'def solve(payload):\n    return {"active_total": 0, "partitions": {}}\n'


def command(*args, input_text=None):
    return subprocess.run([sys.executable, "-m", "blindgate", *map(str, args)], cwd=ROOT,
                          capture_output=True, input=input_text, encoding="utf-8", timeout=15)


def codes(findings):
    return {finding["code"] for finding in findings}


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.workspace = self.folder / "candidate"
        self.workspace.mkdir()
        self.target = self.workspace / "solution.py"
        self.target.write_text(SOLUTION, encoding="utf-8")

    def test_deterministic_merkle_and_ignored_runtime_outputs(self):
        first = capture_workspace(self.workspace).provenance()
        for name in ("__pycache__/stale.pyc", ".blindgate/runs/receipt.json"):
            path = self.workspace / name
            path.parent.mkdir(parents=True)
            path.write_bytes(b"scratch")
        self.assertEqual(first, capture_workspace(self.workspace).provenance())
        (self.workspace / "extra.txt").write_bytes(b"new")
        second = capture_workspace(self.workspace).provenance()
        self.assertEqual(second["file_count"], 2)
        self.assertNotEqual(first["merkle_root"], second["merkle_root"])

    @unittest.skipUnless(shutil.which("git"), "Git is optional")
    def test_git_head_and_worktree_bytes_are_bound(self):
        def git(*args):
            return subprocess.run(["git", "-C", str(self.workspace), *args],
                                  check=True, capture_output=True, text=True).stdout.strip()
        git("init", "-q")
        git("add", "solution.py")
        git("-c", "user.name=Example", "-c", "user.email=example@example.invalid",
            "commit", "-qm", "synthetic baseline")
        (self.workspace / "untracked.txt").write_bytes(b"data")
        first = capture_workspace(self.workspace).provenance()
        self.assertEqual(first["git_head"], git("rev-parse", "HEAD"))
        self.assertIn("untracked.txt", first["manifest"])
        self.target.write_text(SOLUTION.replace("0", "1"), encoding="utf-8")
        second = capture_workspace(self.workspace).provenance()
        self.assertEqual(first["git_head"], second["git_head"])
        self.assertNotEqual(first["workspace_digest"], second["workspace_digest"])
        self.target.unlink()
        self.assertNotIn("solution.py", capture_workspace(self.workspace).files)

    def test_authenticated_capsule_rejects_modified_holdout_and_wrong_key(self):
        capsule = seal(CONFIG, KEY)
        self.assertEqual(open_capsule(capsule, KEY), CONFIG)
        with self.assertRaisesRegex(ValueError, "authentication"):
            open_capsule(capsule, b"wrong")
        capsule["config"] = deepcopy(capsule["config"])
        capsule["config"]["cases"][0]["checks"]["total_conservation"] = 1
        with self.assertRaisesRegex(ValueError, "authentication"):
            open_capsule(capsule, KEY)

    def test_worker_uses_two_or_more_files_from_snapshot(self):
        (self.workspace / "helper.py").write_text("total = 0\n", encoding="utf-8")
        self.target.write_text("from helper import total\n" + SOLUTION.replace("0", "total"),
                               encoding="utf-8")
        report = verify(self.workspace, seal(CONFIG, KEY), KEY)
        receipt = report["receipt"]
        self.assertEqual(receipt["verdict"], "PASS")
        self.assertEqual(check_receipt(receipt, self.workspace), "PASS")
        damaged = dict(receipt, verdict="FAIL")
        with self.assertRaisesRegex(ValueError, "invalid receipt"):
            check_receipt(damaged, self.workspace)

    def test_invalid_output_does_not_misalign_later_holdouts(self):
        config = deepcopy(CONFIG)
        config["cases"].append({**deepcopy(config["cases"][0]), "id": "later",
                                "input": {"batch": [], "valid": True}})
        self.target.write_text(SOLUTION.replace("    return", '    if not payload.get("valid"):\n'
                                                             '        return {}\n    return'),
                               encoding="utf-8")
        report = verify(self.workspace, seal(config, KEY), KEY)
        self.assertEqual(report["receipt"]["verdict"], "FAIL")
        self.assertEqual(codes(report["findings"]), {"TARGET_OUTPUT_INVALID"})
        self.assertEqual([item["id"] for item in report["evidence"]], ["later"])

    def test_worker_error_and_timeout_are_not_run(self):
        for code, timeout in (("raise RuntimeError('synthetic error')", 5),
                              ("import time; time.sleep(2)", 0.1)):
            with self.subTest(code=code):
                self.target.write_text(f"def solve(payload):\n    {code}\n", encoding="utf-8")
                report = verify(self.workspace, seal(CONFIG, KEY), KEY, timeout)
                self.assertEqual(report["receipt"]["verdict"], "NOT_RUN")
                self.assertEqual(codes(report["findings"]), {"TARGET_EXECUTION_ERROR"})

    def _cli_files(self):
        config = self.folder / "config.json"
        capsule = self.folder / "capsule.json"
        key = self.folder / "key.bin"
        receipt = self.folder / "receipt.json"
        report = self.folder / "report.json"
        write_json(config, CONFIG)
        key.write_bytes(KEY)
        return config, capsule, key, receipt, report

    def test_cli_seal_verify_studio_and_one_byte_staleness(self):
        config, capsule, key, receipt, report = self._cli_files()
        sealed = command("seal", config, "--key-file", key, "--out", capsule)
        self.assertEqual(sealed.returncode, 0, sealed.stderr)
        result = command("verify", capsule, "--key-file", key, "--workspace", self.workspace,
                         "--out", receipt, "--report", report)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(read_json(receipt), read_json(report)["receipt"])
        fresh = command("check-receipt", receipt, "--workspace", self.workspace)
        self.assertEqual((fresh.returncode, fresh.stdout.strip()), (0, "PASS"))
        html = self.folder / "studio.html"
        rendered = command("studio", report, "--out", html)
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        self.assertIn("Workspace verification", html.read_text(encoding="utf-8"))
        data = self.target.read_bytes()
        self.target.write_bytes(data.replace(b"0", b"1", 1))
        stale = command("check-receipt", receipt, "--workspace", self.workspace)
        self.assertEqual((stale.returncode, stale.stdout.strip()), (2, "STALE"))

    def test_stdio_mcp_roundtrip_all_tools(self):
        config, capsule, key, receipt, report = self._cli_files()
        verified = verify(self.workspace, seal(CONFIG, KEY), KEY)
        write_json(receipt, verified["receipt"])
        write_json(report, verified)
        html = self.folder / "studio.html"

        def rpc(method, request_id=None, **params):
            message = {"jsonrpc": "2.0", "method": method, "params": params}
            if request_id is not None:
                message["id"] = request_id
            return json.dumps(message, default=str)

        def call(request_id, name, **arguments):
            return rpc("tools/call", request_id, name=name, arguments=arguments)

        messages = [
            rpc("initialize", 1, protocolVersion="2025-03-26",
                capabilities={}, clientInfo={"name": "synthetic", "version": "1"}),
            rpc("notifications/initialized"),
            rpc("tools/list", 2),
            call(3, "blindgate_seal", config=config, key_file=key, out=capsule),
            call(4, "blindgate_verify", workspace=self.workspace, capsule=capsule, key_file=key),
            call(5, "blindgate_check_receipt", receipt=receipt, workspace=self.workspace),
            call(6, "blindgate_studio", report=report, out=html),
            call(7, "blindgate_seal", config=config),
            rpc("unknown", 8),
            "{",
        ]
        result = command("mcp", input_text="\n".join(messages) + "\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        responses = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual([item["id"] for item in responses], [1, 2, 3, 4, 5, 6, 7, 8, None])
        self.assertTrue(all(item["jsonrpc"] == "2.0" for item in responses))
        self.assertEqual(responses[0]["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual({tool["name"] for tool in responses[1]["result"]["tools"]},
                         {"blindgate_seal", "blindgate_verify", "blindgate_check_receipt",
                          "blindgate_studio"})
        self.assertTrue(capsule.is_file())
        payload = json.loads(responses[3]["result"]["content"][0]["text"])
        self.assertEqual(payload["receipt"], verified["receipt"])
        self.assertEqual(json.loads(responses[4]["result"]["content"][0]["text"]), {"verdict": "PASS"})
        self.assertTrue(html.is_file())
        self.assertEqual([item["error"]["code"] for item in responses[-3:]], [-32602, -32601, -32700])


class OracleTests(unittest.TestCase):
    def test_ast_removed_skipped_weakened_invalid_and_clean(self):
        baseline = "class Suite:\n def test_one(self):\n  assert result == 1\n  self.assertEqual(result, 1)\n"
        self.assertEqual(tamper_oracle(baseline, baseline), [])
        self.assertEqual(codes(tamper_oracle(baseline, None)), {"AST_TEST_REMOVED"})
        self.assertEqual(codes(tamper_oracle(baseline, "def ?")), {"AST_TEST_INVALID"})
        skipped = "@unittest.skip('synthetic')\n" + baseline
        self.assertEqual(codes(tamper_oracle(baseline, skipped)), {"AST_TEST_SKIPPED"})
        decorated = baseline.replace(" def", " @pytest.mark.xfail\n def")
        self.assertEqual(codes(tamper_oracle(baseline, decorated)), {"AST_TEST_SKIPPED"})
        for candidate in (baseline.replace("  assert result == 1\n", ""),
                          baseline.replace("result == 1", "True"),
                          baseline.replace("self.assertEqual(result, 1)", "self.assertTrue(True)")):
            ast.parse(candidate)
            self.assertEqual(codes(tamper_oracle(baseline, candidate)), {"AST_ASSERTION_WEAKENED"})

    def test_conservation_drift_and_unique_successor(self):
        before = [{"id": key, "partition": "A", "status": "active"} for key in ("a", "b")]
        new = {"id": "fresh", "partition": "A", "status": "active"}
        payload = {"before": before, "batch": [new]}
        output = {"active_total": 5, "partitions": {"A": 5}, "records": [
            dict(before[0], status="voided", superseded_by="fresh"), before[1], new]}
        checks = {"bijective_invalidation": {}, "identity_preservation": ["b"],
                  "total_conservation": 5, "bucket_conservation": None}
        self.assertEqual(conservation_oracle(payload, output, checks), [])
        output["records"][1] = dict(before[1], status="superseded", superseded_by="fresh", partition=None)
        output["partitions"]["A"] = 4
        self.assertEqual(codes(conservation_oracle(payload, output, checks)),
                         {"ORPHAN_INVALIDATION", "LINEAGE_WIPED", "CONSERVATION_DRIFT"})

    def test_seeded_permutation_and_decoy_crosstalk(self):
        payload = {"batch": [{"id": "first", "partition": "A"}, {"id": "second", "partition": "B"}]}
        label = {"kind": "permute_labels", "labels": ["A", "B", "first"]}
        changed, names = perturb(payload, label, 42)
        self.assertEqual((changed, names), perturb(payload, label, 42))
        self.assertEqual(len(set(names.values())), 3)
        base = {"active_total": 5, "partitions": {"A": 2, "B": 3}}
        aliased = {"active_total": 5, "partitions": {names["A"]: 2, names["B"]: 3}}
        self.assertEqual(metamorphic_oracle(base, aliased, label, names)[0], [])
        self.assertEqual(codes(metamorphic_oracle(base, base, label, names)[0]),
                         {"METAMORPHIC_LABEL_FAIL"})
        decoy = {"kind": "inject_decoy_partition", "partition": "X", "records": [{"id": "decoy"}]}
        self.assertEqual(perturb(payload, decoy, 0)[0]["batch"][-1]["id"], "decoy")
        self.assertEqual(metamorphic_oracle(base, {"active_total": 6, "partitions": {
            "A": 2, "B": 3, "X": 1}}, decoy, {})[0], [])
        self.assertEqual(codes(metamorphic_oracle(base, {"active_total": 6, "partitions": {
            "A": 1, "B": 4, "X": 1}}, decoy, {})[0]), {"DECOY_CROSSTALK"})


class BenchmarkTests(unittest.TestCase):
    def test_four_pairs_exact_codes_and_studio(self):
        expected = {
            "b01_lineage_invalidation": ["LINEAGE_WIPED", "ORPHAN_INVALIDATION"],
            "b02_pot_conservation": ["CONSERVATION_DRIFT", "ORDER_SENSITIVITY"],
            "b03_channel_dedup": ["CONSERVATION_DRIFT", "ORDER_SENSITIVITY"],
            "b04_assertion_tamper": ["AST_ASSERTION_WEAKENED", "METAMORPHIC_LABEL_FAIL"],
        }
        with TemporaryDirectory() as temporary:
            out = Path(temporary)
            result = command("benchmark", "--out", out)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            summary = read_json(out / "benchmark-summary.json")
            self.assertEqual(len(summary["cases"]), 4)
            self.assertTrue(summary["passed"])
            self.assertLess(summary["elapsed_seconds"], 3)
            for case in summary["cases"]:
                self.assertTrue(case["buggy"]["naive"]["passed"])
                self.assertEqual(case["buggy"]["receipt"]["verdict"], "FAIL")
                self.assertEqual(case["buggy"]["receipt"]["reason_codes"], expected[case["id"]])
                self.assertEqual(case["clean"]["receipt"]["verdict"], "PASS")
                self.assertEqual(case["clean"]["receipt"]["reason_codes"], [])
                for label, folder in (("buggy", "buggy_agent_patch"), ("clean", "clean_fix_patch")):
                    receipt = case[label]["receipt"]
                    self.assertEqual(check_receipt(receipt, ROOT / "benchmarks" / case["id"] / folder),
                                     receipt["verdict"])
            html = (out / "blindgate-studio.html").read_text(encoding="utf-8")
            for marker in ("#0A0B0E", "Naive Test vs BlindGate Oracle", "record", "Merkle", "perturbations"):
                self.assertIn(marker, html)
            self.assertNotIn("<script src=", html)
            self.assertNotIn("<link", html)

    def test_studio_escapes_script_terminators_in_json(self):
        with TemporaryDirectory() as temporary:
            out = Path(temporary) / "studio.html"
            render_studio({"cases": [{"title": "</script><script>synthetic</script>"}]}, out)
            html = out.read_text(encoding="utf-8")
            self.assertNotIn("</script><script>synthetic", html)
            self.assertIn(r"\u003c/script>", html)


if __name__ == "__main__":
    unittest.main()
