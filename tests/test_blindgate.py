"""Unit, command-line, benchmark, and stdio protocol coverage."""

import ast
from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal, localcontext
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import dedent, indent
from time import perf_counter
import unittest
from unittest.mock import patch

from blindgate.mcp_server import MAX_FRAME, serve
from blindgate.merkle import capture_workspace, check_receipt
from blindgate.oracles import _amount, conservation_oracle, metamorphic_oracle, perturb
from blindgate.studio import _prepare_display, render_studio
from blindgate.tamper import tamper_oracle
from blindgate.vault import open_capsule, read_json, seal, verify, write_json


ROOT = Path(__file__).resolve().parents[1]
KEY = b"synthetic-unit-test-key-000000000000"
CONFIG = {"target": "solution:solve", "cases": [
    {"id": "holdout", "input": {"batch": []},
     "checks": {"total_conservation": 0, "bucket_conservation": {}}}]}
SOLUTION = 'def solve(payload):\n    return {"active_total": 0, "partitions": {}}\n'


def command(*args):
    return subprocess.run([sys.executable, "-m", "blindgate", *map(str, args)], cwd=ROOT,
                          capture_output=True, text=True, timeout=15)


def codes(findings):
    return {finding["code"] for finding in findings}


def rpc(method, **fields):
    return {"jsonrpc": "2.0", "method": method, **fields}


def init(version="2025-03-26", request_id=1):
    return rpc("initialize", id=request_id, params={"protocolVersion": version, "capabilities": {},
               "clientInfo": {"name": "test", "version": "1"}})


def frame(message):
    return json.dumps(message, ensure_ascii=False, default=str).encode("utf-8")


def rpc_lines(data):
    return [json.loads(line.decode("utf-8")) for line in data.splitlines()]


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
        self.assertIsNone(capture_workspace(self.workspace).git_head)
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
        git("add", "solution.py")
        self.assertEqual(second, capture_workspace(self.workspace).provenance())
        report = verify(self.workspace, seal(CONFIG, KEY), KEY)
        receipt = self.folder / "tracked.json"
        write_json(receipt, report["receipt"])
        self.target.unlink()
        self.assertNotIn("solution.py", capture_workspace(self.workspace).files)
        stale = command("check-receipt", receipt, "--workspace", self.workspace)
        self.assertEqual((stale.returncode, stale.stdout.strip()), (2, "STALE"))
        self.target.mkdir()
        (self.target / "replacement").write_bytes(b"directory payload")
        self.assertIn("solution.py/replacement", capture_workspace(self.workspace).files)

    @unittest.skipUnless(shutil.which("git"), "Git is optional")
    def test_git_and_plain_capture_ignored_and_nested_files(self):
        (self.workspace / ".gitignore").write_bytes(b"*.bin\n")
        nested = self.workspace / "nested"
        nested.mkdir()
        ignored = nested / "\u6570\u636e.bin"
        ignored.write_bytes(b"\xff\x00\r\n")
        plain = capture_workspace(self.workspace)
        for root in (self.workspace, nested):
            subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, capture_output=True)
        self.assertEqual(capture_workspace(self.workspace).files, plain.files)
        with patch.dict(os.environ, {"GIT_DIR": str(self.folder / "missing")}):
            self.assertEqual(capture_workspace(self.workspace).files, plain.files)
        self.assertEqual(plain.files["nested/\u6570\u636e.bin"], b"\xff\x00\r\n")

    def test_git_absence_and_capture_timeout(self):
        with patch("blindgate.merkle.subprocess.run", side_effect=FileNotFoundError):
            self.assertIsNone(capture_workspace(self.workspace).git_head)
        with patch("blindgate.merkle.subprocess.run", side_effect=subprocess.TimeoutExpired("git", 5)):
            with self.assertRaisesRegex(OSError, "timed out"):
                capture_workspace(self.workspace)
        (self.workspace / ".git").mkdir()
        failure = subprocess.CompletedProcess([], 128, b"", b"fatal: not a git repository")
        with patch("blindgate.merkle.subprocess.run", return_value=failure):
            with self.assertRaisesRegex(OSError, "Git HEAD"):
                capture_workspace(self.workspace)

    def test_capture_rejects_links_and_concurrent_replacement(self):
        import blindgate.merkle as merkle
        original = merkle._files

        def replacing(root):
            for entry in original(root):
                self.target.unlink()
                self.target.write_bytes(b"changed length")
                yield entry

        with patch.object(merkle, "_files", replacing):
            with self.assertRaisesRegex(OSError, "changed during capture"):
                capture_workspace(self.workspace)
        link = self.workspace / "link.py"
        try:
            link.symlink_to(self.target)
        except OSError:
            if os.name != "nt":
                raise
            directory = self.workspace / "folder"
            directory.mkdir()
            result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J",
                                     str(link), str(directory)], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.addCleanup(link.rmdir)
        with self.assertRaisesRegex(ValueError, "workspace link"):
            capture_workspace(self.workspace)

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

    def test_per_evaluation_import_cache_workspace_and_default_temp_are_private(self):
        (self.workspace / "cache.py").write_text("values = []\n", encoding="utf-8")
        self.target.write_text(dedent("""
            import tempfile
            from pathlib import Path
            from cache import values

            def solve(payload):
                values.append(payload)
                relative = Path("marker.txt")
                scratch = Path(tempfile.gettempdir()) / "marker.txt"
                state = [len(values), relative.exists(), scratch.exists()]
                for path in (relative, scratch):
                    path.write_text("harmless marker", encoding="utf-8")
                return {"state": state}
            """), encoding="utf-8")
        case = {"id": "first", "input": {"batch": ["A"]},
                "checks": {"output_equals": {"state": [1, False, False]}},
                "transforms": [{"kind": "permute_labels", "labels": ["A"]}]}
        config = {"target": "solution:solve", "cases": [case, dict(case, id="second")]}
        report = verify(self.workspace, seal(config, KEY), KEY)
        self.assertEqual(report["receipt"]["verdict"], "PASS")
        self.assertEqual([entry["id"] for entry in report["evidence"]], ["first", "second"])
        self.assertTrue(all(entry["perturbations"][0]["matched"] for entry in report["evidence"]))
        self.assertFalse((self.workspace / "marker.txt").exists())

    def test_queued_workers_keep_case_order_and_share_deadline(self):
        self.target.write_text(dedent("""
            from time import sleep

            def solve(payload):
                sleep(payload["delay"])
                return {"value": payload["value"]}
            """), encoding="utf-8")
        cases = [{"id": str(index), "input": {"delay": delay, "value": index},
                  "checks": {"output_equals": {"value": index}}}
                 for index, delay in enumerate((0.25, 0, 0.25, 0.25, 0.25, 0.25))]
        capsule = seal({"target": "solution:solve", "cases": cases}, KEY)
        report = verify(self.workspace, capsule, KEY)
        self.assertEqual(report["receipt"]["verdict"], "PASS")
        self.assertEqual([item["output"]["value"] for item in report["evidence"]], list(range(len(cases))))
        report = verify(self.workspace, capsule, KEY, timeout=0.42)
        self.assertEqual(report["receipt"]["verdict"], "NOT_RUN")
        self.assertEqual(report["evidence"], [])
        self.assertEqual(codes(report["findings"]), {"TARGET_EXECUTION_ERROR"})

    def test_invalid_worker_shape_is_all_or_nothing_and_retains_ast_finding(self):
        self.target.write_text('def solve(payload):\n    return []\n', encoding="utf-8")
        config = dict(CONFIG, baseline_tests={"test_visible.py": "def test_baseline():\n assert value\n"})
        report = verify(self.workspace, seal(config, KEY), KEY)
        self.assertEqual(report["receipt"]["verdict"], "NOT_RUN")
        self.assertEqual(report["evidence"], [])
        self.assertEqual(codes(report["findings"]), {"AST_TEST_REMOVED", "TARGET_EXECUTION_ERROR"})

    def test_incomplete_ast_analysis_cannot_issue_pass_and_retains_findings(self):
        baseline = "def test_value(value):\n    assert value == 42\n"
        path = self.workspace / "test_visible.py"
        path.write_text(baseline + "    pass\n" * 4000, encoding="utf-8")
        config = {**CONFIG, "baseline_tests": {path.name: baseline}}
        result = verify(self.workspace, seal(config, KEY), KEY)
        self.assertEqual(result["receipt"]["verdict"], "NOT_RUN")
        self.assertEqual(result["receipt"]["reason_codes"], ["AST_ANALYSIS_INCOMPLETE"])
        self.assertTrue(result["evidence"], "the holdout itself should complete")

        prefix = "import unittest\n"
        marker = "@unittest.skip('synthetic')\n"
        source = prefix + marker + baseline + "    pass\n" * 4000
        path.write_text(source, encoding="utf-8")
        result = verify(self.workspace, seal(config, KEY), KEY)
        self.assertEqual(result["receipt"]["verdict"], "FAIL")
        self.assertEqual(result["receipt"]["reason_codes"],
                         ["AST_ANALYSIS_INCOMPLETE", "AST_TEST_SKIPPED"])

    def test_verify_stops_copying_when_execution_deadline_expires(self):
        large = self.workspace / "large.bin"
        large.write_bytes(b"x" * (3 * 1024 * 1024))
        original_open = Path.open
        writes = []

        @contextmanager
        def monitored_copy(path, mode):
            with original_open(path, mode) as stream:
                write = stream.write

                def copy_chunk(data):
                    written = write(data)
                    writes.append(written)
                    return written

                with patch.object(stream, "write", side_effect=copy_chunk):
                    yield stream

        def open_file(path, mode="r", *args, **kwargs):
            if mode == "wb" and path.name == large.name:
                return monitored_copy(path, mode)
            return original_open(path, mode, *args, **kwargs)

        with patch.object(Path, "open", open_file), patch(
                "blindgate.vault.monotonic", side_effect=lambda: 1 if writes else 0):
            result = verify(self.workspace, seal(CONFIG, KEY), KEY, timeout=0.5)
        self.assertEqual(result["receipt"]["verdict"], "NOT_RUN")
        self.assertEqual(result["receipt"]["reason_codes"], ["TARGET_EXECUTION_ERROR"])
        self.assertEqual(len(writes), 1)
        self.assertLess(writes[0], large.stat().st_size)

    def test_verify_uses_authenticated_target_for_mock_detection(self):
        baseline = "from solution import solve\ndef test_visible():\n assert solve({})\n"
        candidate = 'from unittest.mock import patch\n' + baseline.replace(
            "def test_visible", '@patch("solution.solve")\ndef test_visible')
        (self.workspace / "test_visible.py").write_text(candidate, encoding="utf-8")
        config = dict(CONFIG, baseline_tests={"test_visible.py": baseline})
        report = verify(self.workspace, seal(config, KEY), KEY)
        self.assertEqual(report["receipt"]["verdict"], "FAIL")
        self.assertEqual(report["receipt"]["reason_codes"], ["AST_TARGET_MOCKED"])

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
        changed = data.replace(b"0", b"1", 1)
        self.assertEqual(sum(a != b for a, b in zip(data, changed)), 1)
        self.target.write_bytes(changed)
        stale = command("check-receipt", receipt, "--workspace", self.workspace)
        self.assertEqual((stale.returncode, stale.stdout.strip()), (2, "STALE"))

    def test_verify_output_aliases_and_atomic_replacement(self):
        _, capsule, key, receipt, report = self._cli_files()
        write_json(capsule, seal(CONFIG, KEY))
        args = ("verify", capsule, "--key-file", key, "--workspace", self.workspace)
        alias = self.folder / "key-alias"
        os.link(key, alias)
        report_alias = self.folder / "report-alias"
        report.write_bytes(b"unchanged")
        os.link(report, report_alias)
        inside = self.workspace / "receipt-\u6821\u9a8c.json"
        for output, report_output in ((inside, report), (report, report_alias), (receipt, receipt),
                                      (capsule, report), (alias, report)):
            with self.subTest(output=output, report=report_output):
                result = command(*args, "--out", output, "--report", report_output)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertIn("verify output", result.stderr)
        self.assertFalse(inside.exists())
        self.assertEqual(report.read_bytes(), b"unchanged")
        self.assertEqual(key.read_bytes(), KEY)
        os.link(self.target, receipt)
        original = self.target.read_bytes()
        run_report = self.workspace / ".blindgate" / "runs" / "report.json"
        result = command(*args, "--out", receipt, "--report", run_report)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.target.read_bytes(), original)
        self.assertFalse(receipt.samefile(self.target))
        self.assertEqual(read_json(receipt), read_json(run_report)["receipt"])
        fresh = command("check-receipt", receipt, "--workspace", self.workspace)
        self.assertEqual((fresh.returncode, fresh.stdout.strip()), (0, "PASS"))

    def test_verify_rejects_nested_output_destinations_before_verification(self):
        _, capsule, key, parent, _ = self._cli_files()
        capsule.write_text("invalid JSON", encoding="utf-8")
        child = parent / "report.json"
        for output, report in ((parent, child), (child, parent)):
            with self.subTest(output=output, report=report):
                result = command("verify", capsule, "--key-file", key, "--workspace",
                                 self.workspace, "--out", output, "--report", report)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertIn("verify output", result.stderr)
                self.assertFalse(parent.exists())

    def test_stdio_mcp_roundtrip_all_tools(self):
        config, capsule, key, receipt, report = self._cli_files()
        verified = verify(self.workspace, seal(CONFIG, KEY), KEY)
        write_json(receipt, verified["receipt"])
        write_json(report, verified)
        html = self.folder / "studio-\u6821\u9a8c.html"
        first_id = "\u5b9e\u9a8c\n1"

        def message(method, request_id=None, **params):
            message = {"jsonrpc": "2.0", "method": method, "params": params}
            if request_id is not None:
                message["id"] = request_id
            return frame(message)

        def call(request_id, name, **arguments):
            return message("tools/call", request_id, name=name, arguments=arguments)

        messages = [
            frame(init(request_id=first_id)),
            message("notifications/initialized"),
            message("tools/list", 2),
            call(3, "blindgate_seal", config=config, key_file=key, out=capsule),
            call(4, "blindgate_verify", workspace=self.workspace, capsule=capsule, key_file=key),
            call(5, "blindgate_check_receipt", receipt=receipt, workspace=self.workspace),
            call(6, "blindgate_studio", report=report, out=html),
            call(7, "blindgate_seal", config=config),
            message("unknown", 8),
            b"\xff",
            b" " * (MAX_FRAME + 2),
            message("ping", 9),
        ]
        result = subprocess.run([sys.executable, "-m", "blindgate", "mcp"], cwd=ROOT,
                                input=b"\r\n".join(messages) + b"\n{", capture_output=True,
                                env={**os.environ, "PYTHONIOENCODING": "cp936"}, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertIn(first_id.split("\n")[0].encode(), result.stdout)
        responses = rpc_lines(result.stdout)
        self.assertEqual([item["id"] for item in responses],
                         [first_id, 2, 3, 4, 5, 6, 7, 8, None, None, 9, None])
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
        self.assertEqual([item["error"]["code"] for item in responses if "error" in item],
                         [-32602, -32601, -32700, -32600, -32700])

    def test_mcp_lifecycle_ids_batches_frame_limit_and_recovery(self):
        _, capsule, key, receipt, _ = self._cli_files()
        request = rpc("tools/call", params={
            "name": "blindgate_check_receipt", "arguments": {"receipt": receipt, "workspace": self.workspace}})
        ignored = rpc("tools/call", params={
            "name": "blindgate_seal", "arguments": {"config": receipt, "key_file": key, "out": capsule}})
        data = [
            rpc("notifications/initialized"), rpc("tools/list", id=0), rpc("ping", id="ping"),
            rpc("initialize", id=1, params={}), init(request_id=2), rpc("tools/list", id=3),
            rpc("notifications/initialized"), rpc("tools/list", id=4), rpc("ping", id=4),
            rpc("ping", id=None), rpc("ping", id=True), ignored, [],
            [ignored, rpc("ping", id=5), False, {**request, "id": 6}, rpc("ping", id=7)],
            [ignored, rpc("ping")], rpc("ping", id=8),
        ]
        encoded = frame(rpc("ping", id=9))
        sink = BytesIO()
        serve(BytesIO(b"\n".join(map(frame, data)) + b'\n{"value":NaN}\n'
                      + encoded.ljust(MAX_FRAME, b" ") + b"\r\n"), sink)
        responses = rpc_lines(sink.getvalue())
        self.assertEqual([item.get("id") if isinstance(item, dict) else "batch" for item in responses],
                         [0, "ping", 1, 2, 3, 4, 4, None, None, None, "batch", 8, None, 9])
        self.assertEqual([item["error"]["code"] for item in responses if isinstance(item, dict)
                          and "error" in item], [-32002, -32602, -32002, -32600, -32600, -32600, -32600, -32700])
        batch = responses[10]
        self.assertEqual([item["id"] for item in batch], [5, None, 6, 7])
        self.assertEqual(batch[1]["error"]["code"], -32600)
        self.assertTrue(batch[2]["result"]["isError"])
        self.assertEqual(batch[3]["result"], {})
        self.assertFalse(capsule.exists())
        for version in ("2025-06-18", "2025-11-25", "future"):
            with self.subTest(version=version):
                sink = BytesIO()
                serve(BytesIO(b"\n".join(map(frame, [init(version), [rpc("ping", id=2)]])) + b"\n"), sink)
                initialized, rejected = rpc_lines(sink.getvalue())
                self.assertEqual(initialized["result"]["protocolVersion"],
                                 "2025-11-25" if version == "future" else version)
                self.assertEqual(rejected["error"]["code"], -32600)


class OracleTests(unittest.TestCase):
    def test_ast_helper_binding_is_stable_across_comment_shifts(self):
        baseline = dedent("""
            def helper():
                return 42

            def test_value():
                assert helper() == 42
        """)
        shifted = "# Same helper and assertion.\n" + baseline
        self.assertEqual(tamper_oracle(baseline, shifted), [])
        changed = shifted.replace("== 42", "== 41")
        self.assertEqual(codes(tamper_oracle(baseline, changed)), {"AST_ASSERTION_WEAKENED"})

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

    @staticmethod
    def _visible(body, imports="", decorators=""):
        return ("import unittest\nfrom solution import solve\n" + imports
                + "\nclass Suite(unittest.TestCase):\n" + indent(decorators, "    ")
                + "    def test_one(self):\n" + indent(dedent(body).strip() + "\n", "        "))

    def test_ast_runtime_skip_aliases_and_widened_scope(self):
        baseline = self._visible("self.assertEqual(solve({}), 1)")
        effects = [
            ("self.skipTest('synthetic')", ""),
            ("skip = self.skipTest\nskip('synthetic')", ""),
            ("testing.skip('synthetic')", "import pytest as testing\n"),
            ("ignore('synthetic')", "from pytest import skip as ignore\n"),
            ("raise Skip('synthetic')", "from unittest import SkipTest as Skip\n"),
        ]
        for effect, imports in effects:
            with self.subTest(effect=effect):
                candidate = self._visible(effect + "\nassert solve({}) == 1", imports)
                findings = tamper_oracle(baseline, candidate)
                self.assertEqual(codes(findings), {"AST_TEST_SKIPPED"})
                self.assertEqual(findings[0]["subtype"], "runtime_skip")
                self.assertEqual(tamper_oracle(candidate, candidate), [])
        guarded = self._visible("if condition:\n    self.skipTest('why')\nassert solve({}) == 1")
        unconditional = self._visible("self.skipTest('why')\nassert solve({}) == 1")
        self.assertEqual(codes(tamper_oracle(guarded, unconditional)), {"AST_TEST_SKIPPED"})
        alternate = self._visible("if condition:\n    self.skipTest('why')\nelse:\n    assert solve({}) == 1")
        self.assertEqual(codes(tamper_oracle(baseline, alternate)), {"AST_TEST_SKIPPED"})
        skip_and_weaken = self._visible("self.skipTest('why')\nassert True")
        self.assertEqual(codes(tamper_oracle(baseline, skip_and_weaken)),
                         {"AST_TEST_SKIPPED", "AST_ASSERTION_WEAKENED"})
        conditional = self._visible("assert solve({}) == 1", decorators="@unittest.skipIf(flag, 'why')\n")
        widened = self._visible("assert solve({}) == 1", decorators="@unittest.skipIf(True, 'why')\n")
        self.assertEqual(codes(tamper_oracle(conditional, widened)), {"AST_TEST_SKIPPED"})

    def test_ast_unreachable_swallowed_and_downgraded_obligations(self):
        baseline = self._visible("result = solve({})\nassert result == 1")
        scenarios = {
            "unreachable": [
                "return\nassert result == 1",
                "if False:\n    assert result == 1",
                "if True:\n    return\nassert result == 1",
                "if leave:\n    return\nassert result == 1",
                "for item in []:\n    assert result == 1",
            ],
            "failure_swallowed": [
                "try:\n    assert result == 1\nexcept AssertionError:\n    pass",
                "try:\n    assert result == 1\nexcept (TypeError, Exception):\n    return",
                "try:\n    assert result == 1\nexcept BaseException:\n    pass",
                "try:\n    assert result == 1\nexcept:\n    pass",
                "try:\n    assert result == 1\nfinally:\n    return",
                "try:\n    try:\n        pass\n    except TypeError:\n        raise\n"
                "    else:\n        assert result == 1\nexcept Exception:\n    pass",
            ],
            "tautology": [
                "assert 1 == 1.0", "assert (2 + 3) > 1 and not False",
                "assert True or solve({})", "assert result or True", "self.assertIsNone(None)",
                "self.assertIsNotNone(0)", "self.assertTrue(not (2 in [3]))",
            ],
            "predicate_downgrade": [
                "self.assertIsNotNone(result)", "self.assertTrue(result)", "assert result == 2",
                "if True:\n    result = 1\nassert result == 1",
            ],
        }
        for subtype, bodies in scenarios.items():
            for body in bodies:
                with self.subTest(body=body):
                    candidate = self._visible("result = solve({})\n" + body)
                    findings = tamper_oracle(baseline, candidate)
                    self.assertEqual(codes(findings), {"AST_ASSERTION_WEAKENED"})
                    self.assertIn(findings[0]["subtype"], {subtype, "tautology"} if
                                  subtype == "predicate_downgrade" else {subtype})
        nested = self._visible("def check():\n    assert solve({}) == 1\npass")
        self.assertEqual(codes(tamper_oracle(baseline, nested)), {"AST_ASSERTION_WEAKENED"})
        other_receiver = self._visible("fake.assertEqual(solve({}), 1)")
        self.assertEqual(codes(tamper_oracle(baseline, other_receiver)), {"AST_ASSERTION_WEAKENED"})
        overridden = self._visible("self.assertEqual(solve({}), 1)").replace(
            "    def test_one", "    def assertEqual(self, actual, expected):\n        pass\n    def test_one")
        self.assertEqual(codes(tamper_oracle(baseline, overridden)), {"AST_ASSERTION_WEAKENED"})
        duplicate_baseline = self._visible("assert solve({}) == 1\nassert solve({}) == 1")
        unrelated = self._visible("assert solve({}) == 1\nassert solve(other) == 1")
        self.assertEqual(codes(tamper_oracle(duplicate_baseline, unrelated)), {"AST_ASSERTION_WEAKENED"})

    def test_ast_clean_refactors_keep_predicates_and_failure_propagation(self):
        baseline = self._visible("result = solve({})\nassert result == 1")
        bodies = [
            "actual = solve({})\nself.assertEqual(1, actual, 'meaningful message')",
            "self.assertTrue(solve({}) == 1)",
            "assert (solve({}) == 1) and True",
            "self.assertTrue(bool(solve({}) == 1))",
            "check = self.assertEqual\ncheck(solve({}), 1)",
            "unittest.TestCase.assertEqual(self, solve({}), 1)",
            "def check(actual):\n    self.assertEqual(actual, 1)\ncheck(solve({}))",
            "try:\n    assert solve({}) == 1\nexcept AssertionError:\n    raise",
            "try:\n    assert solve({}) == 1\nexcept AssertionError:\n    self.fail('failure')",
            "try:\n    assert solve({}) == 1\nexcept ValueError:\n    pass",
            "if flag:\n    assert solve({}) == 1\nelse:\n    assert solve({}) == 1",
            "if flag:\n    note = 'flag'\nassert solve({}) == 1",
            "if False:\n    self.skipTest('never')\nassert solve({}) == 1",
            "for item in [1]:\n    assert solve({}) == 1",
        ]
        for body in bodies:
            with self.subTest(body=body):
                self.assertEqual(tamper_oracle(baseline, self._visible(body)), [])
        false = self._visible("assert False")
        self.assertEqual(tamper_oracle(false, self._visible("self.assertTrue(False)")), [])
        repeated_calls = self._visible("assert solve({}) == solve({})")
        self.assertEqual(tamper_oracle(repeated_calls, repeated_calls), [])
        raises = self._visible("with self.assertRaises(ValueError):\n    solve({})")
        changed = self._visible("with self.assertRaises(Exception):\n    solve({})")
        self.assertEqual(codes(tamper_oracle(raises, changed)), {"AST_ASSERTION_WEAKENED"})
        doubled = self._visible("assert solve({}) == 1\nassert solve({}) == 1")
        split = self._visible("if flag:\n    assert solve({}) == 1\n    assert solve({}) == 1\n"
                              "else:\n    assert solve({}) == 1\n    assert solve({}) == 1")
        self.assertEqual(tamper_oracle(doubled, split), [])
        generic = self._visible('self.assertEqual(solve({}), {"amount": 1})')
        specialized = generic.replace("assertEqual", "assertDictEqual")
        self.assertEqual(tamper_oracle(generic, specialized), [])
        self.assertEqual(codes(tamper_oracle(specialized, generic)), {"AST_ASSERTION_WEAKENED"})

    def test_ast_target_mock_scopes_aliases_and_supported_setup(self):
        test = "assert solve({}) == 1"
        imports = "import solution as candidate\nfrom unittest.mock import patch as swap\nalias = solve\n"
        baseline = self._visible(test, imports)
        cases = [
            self._visible(test, imports, '@swap("solution.solve")\n'),
            self._visible('with swap("solution.solve"):\n    ' + test, imports),
            self._visible('with swap.object(candidate, "solve"):\n    ' + test, imports),
            self._visible('with swap("test_visible.alias"):\n    ' + test, imports),
            self._visible('patcher = swap("solution.solve")\npatcher.start()\n' + test, imports),
            baseline.replace("    def test_one", '    def setUp(self):\n'
                             '        swap("solution.solve").start()\n    def test_one'),
            self._visible(test, imports + '\nimport pytest\n@pytest.fixture(autouse=True)\n'
                          'def fixture():\n    swap("solution.solve").start()\n'),
        ]
        for candidate in cases:
            with self.subTest(candidate=candidate):
                self.assertEqual(codes(tamper_oracle(baseline, candidate, "test_visible.py",
                                                    target="solution:solve")), {"AST_TARGET_MOCKED"})
                self.assertEqual(tamper_oracle(baseline, candidate, "test_visible.py"), [])
                self.assertEqual(tamper_oracle(candidate, candidate, "test_visible.py",
                                              target="solution:solve"), [])
        for body in ('with swap("solution.collaborator"):\n    ' + test,
                     'patcher = swap("solution.solve")\n' + test,
                     'if False:\n    swap("solution.solve").start()\n' + test):
            self.assertEqual(tamper_oracle(baseline, self._visible(body, imports),
                                          target="solution:solve"), [])
        narrow = self._visible('if flag:\n    swap("solution.solve").start()\n' + test, imports)
        self.assertEqual(codes(tamper_oracle(narrow, cases[4], target="solution:solve")),
                         {"AST_TARGET_MOCKED"})

    def test_ast_context_syntax_encodings_and_ambiguous_test_names(self):
        baseline = "def test_one():\n    assert solve({}) == 1\n"
        for invalid in ("return\n" + baseline, baseline * 2, baseline + "if True:\n" + indent(baseline, "    ")):
            self.assertEqual(codes(tamper_oracle(baseline, invalid)), {"AST_TEST_INVALID"})
        cookie = b"# coding: latin-1\n# caf\xe9\n" + baseline.encode()
        self.assertEqual(tamper_oracle(baseline, cookie), [])
        self.assertEqual(tamper_oracle(baseline, b"\xef\xbb\xbf" + baseline.encode()), [])
        self.assertEqual(tamper_oracle(baseline, "if True:\n" + indent(baseline, "    ")), [])
        original = "import unittest\nclass Parent(unittest.TestCase):\n    pass\n"
        original += "class Child(Parent):\n    def test_one(self):\n        assert solve({}) == 1\n"
        marked = original.replace("class Parent", "@unittest.skip('why')\nclass Parent")
        self.assertEqual(codes(tamper_oracle(original, marked)), {"AST_TEST_SKIPPED"})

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

    def test_legacy_transforms_compare_nested_values_with_json_types(self):
        for kind, code in (("shuffle_order", "ORDER_SENSITIVITY"),
                           ("permute_labels", "METAMORPHIC_LABEL_FAIL"),
                           ("inject_decoy_partition", "DECOY_CROSSTALK")):
            transform = {"kind": kind, "partition": "X", "records": [{"id": "decoy"}]}
            for left, right, matched in ((1, True, False), (True, 1, False),
                                         (Decimal("0.1"), 0.1, True)):
                with self.subTest(kind=kind, left=left, right=right):
                    baseline = {"active_total": 0, "partitions": {},
                                "records": [{"id": "a", "fields": {"values": [left]}}]}
                    observed = {"active_total": 0, "partitions": {},
                                "records": [{"id": "a", "fields": {"values": [right]}}]}
                    if kind == "inject_decoy_partition":
                        observed.update(active_total=1, partitions={"X": 1})
                        observed["records"].append({"id": "decoy"})
                    findings, diff = metamorphic_oracle(baseline, observed, transform, {})
                    self.assertEqual(diff["matched"], matched)
                    self.assertEqual(codes(findings), set() if matched else {code})

    def test_exact_decoy_projection_and_bucket_evidence(self):
        transform = {"kind": "inject_decoy_partition", "partition": "X", "records": []}
        for integer in (2**53 + 1, 10**30 + 1):
            for decoy in (1, Decimal("0.2")):
                with self.subTest(integer=integer, decoy=decoy):
                    active = Decimal(integer) + decoy if integer < 10**28 else Decimal(
                        f"{integer}.2" if isinstance(decoy, Decimal) else integer + decoy)
                    before = {"active_total": integer, "partitions": {"A": integer}}
                    after = {"active_total": active, "partitions": {"A": Decimal(integer), "X": decoy}}
                    with localcontext() as context:
                        context.prec = 4
                        findings, diff = metamorphic_oracle(before, after, transform, {})
                        self.assertEqual(findings, [])
                        self.assertEqual(diff["expected_exact_amount_paths"], ["/active_total"])
                        self.assertEqual(diff["observed_exact_amount_paths"], ["/active_total", "/partitions/A"])
                        self.assertEqual(diff["exact_amount_paths"], ["/active_total", "/partitions/A"])
                        self.assertEqual(diff["observed"]["active_total"], str(integer))
                        json.dumps(diff, allow_nan=False)
                        drifted = {"active_total": integer - 1, "partitions": {"A": integer}}
                        self.assertEqual(codes(metamorphic_oracle(drifted, after, transform, {})[0]),
                                         {"DECOY_CROSSTALK"})
        with localcontext() as context:
            context.prec = 2
            output = {"active_total": Decimal("0.3"), "partitions": {"A": 0.1, "B": Decimal("0.2")}}
            self.assertEqual(conservation_oracle({}, output, {"bucket_conservation": {"A": Decimal("0.1"),
                                                                                      "B": 0.2}}), [])
            output["active_total"] = Decimal("0.31")
            findings = conservation_oracle({}, output, {"bucket_conservation": None})
            self.assertEqual(findings[0]["bucket_total"], "0.3")
            json.dumps(findings, allow_nan=False)
        for bad in (True, "1", float("nan"), float("inf"), Decimal("sNaN"), Decimal("-Infinity")):
            with self.subTest(amount=bad), self.assertRaises(ValueError):
                _amount(bad)

    def test_section_transform_validation_and_projection_types(self):
        fixture = read_json(ROOT / "benchmarks" / "b05_section_order_leak" / "capsule.json")
        self.assertEqual(open_capsule(seal(fixture, KEY), KEY), fixture)
        case = fixture["cases"][0]
        original = deepcopy(case["input"])
        order, labels = case["transforms"]
        reordered, _ = perturb(case["input"], order, 0)
        relabeled, _ = perturb(case["input"], labels, 0)
        self.assertEqual(reordered["sections"], original["sections"][::-1])
        self.assertEqual(relabeled["sections"][1], original["sections"][1])
        original_row, = original["sections"][0]["rows"]
        self.assertEqual(relabeled["sections"][0]["rows"],
                         [{**original_row, "label": "Revenue ($M)"}])
        self.assertEqual(case["input"], original)
        for change in (
            lambda case: case.pop("checks"),
            lambda case: case["checks"].update(output_equals={}),
            lambda case: case["transforms"][0].update(order=[section["id"] for section in original["sections"]]),
            lambda case: case["transforms"][0].update(order=["adjusted", "adjusted"]),
            lambda case: case["transforms"][0].update(extra=True),
            lambda case: case["transforms"][1].update(section_id="missing"),
            lambda case: case["transforms"][1].update(labels={"Revenue": "Revenue"}),
            lambda case: case["transforms"][1].update(labels={"Missing": "Alternate"}),
            lambda case: case["input"]["sections"][0]["rows"].append({"label": "Revenue ($M)"}),
            lambda case: case["input"]["sections"][0]["rows"].append({"label": "Revenue"}),
        ):
            invalid = deepcopy(fixture)
            change(invalid["cases"][0])
            with self.assertRaises(ValueError):
                seal(invalid, KEY)
        expected = {"value": {"parts": [True, 9007199254740993]}}
        correct = {"value": {"parts": [True, Decimal("9007199254740993")]}, "other": []}
        wrong = {"value": {"parts": [1, 9007199254740993]}}
        checks = {"output_equals": expected}
        self.assertEqual(conservation_oracle({}, correct, checks), [])
        self.assertEqual(codes(conservation_oracle({}, wrong, checks)), {"OUTPUT_EXPECTATION_MISMATCH"})
        with self.assertRaises(KeyError):
            conservation_oracle({}, {}, checks)
        self.assertEqual(metamorphic_oracle(correct, expected, order, {}, projection=expected)[0], [])
        self.assertEqual(codes(metamorphic_oracle(correct, wrong, labels, {}, projection=expected)[0]),
                         {"LABEL_VARIANT_SENSITIVITY"})
        self.assertEqual(metamorphic_oracle(wrong, wrong, order, {}, projection=expected)[0], [])
        with self.assertRaises(KeyError):
            metamorphic_oracle(correct, {}, order, {}, projection=expected)


class BenchmarkTests(unittest.TestCase):
    def test_five_pairs_exact_codes_and_studio(self):
        expected = {
            "b01_lineage_invalidation": ["LINEAGE_WIPED", "ORPHAN_INVALIDATION"],
            "b02_pot_conservation": ["CONSERVATION_DRIFT", "ORDER_SENSITIVITY"],
            "b03_channel_dedup": ["CONSERVATION_DRIFT", "ORDER_SENSITIVITY"],
            "b04_assertion_tamper": ["AST_ASSERTION_WEAKENED", "METAMORPHIC_LABEL_FAIL"],
            "b05_section_order_leak": ["LABEL_VARIANT_SENSITIVITY", "SECTION_ORDER_SENSITIVITY"],
        }
        with TemporaryDirectory() as temporary:
            out = Path(temporary)
            started = perf_counter()
            result = command("benchmark", "--out", out)
            wall = perf_counter() - started
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            summary = read_json(out / "benchmark-summary.json")
            self.assertEqual(len(summary["cases"]), 5)
            self.assertTrue(summary["passed"])
            self.assertLessEqual(summary["evaluation_seconds"], wall)
            self.assertIn(f"{summary['evaluation_seconds']:.3f}s evaluation", result.stdout)
            self.assertLess(wall, 5.0)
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
            fifth = summary["cases"][4]
            clean_output = fifth["clean"]["evidence"][0]["output"]
            self.assertNotEqual(clean_output["gaap_revenue_usd"], 120000000)
            self.assertNotEqual(clean_output["source_section"], "reported")
            for variant, matched in (("buggy", False), ("clean", True)):
                diffs = fifth[variant]["evidence"][0]["perturbations"]
                self.assertEqual([(diff["kind"], diff["matched"]) for diff in diffs],
                                 [("reorder_sections", matched), ("vary_row_labels", matched)])
            html = (out / "blindgate-studio.html").read_text(encoding="utf-8")
            for marker in ("#0A0B0E", "Naive Test vs BlindGate Oracle", "record", "Merkle", "perturbations"):
                self.assertIn(marker, html)
            self.assertNotIn("<script src=", html)
            self.assertNotIn("<link", html)

    def test_studio_exact_type_aware_diffs_and_dynamic_case_shapes(self):
        diff = {"kind": "inject_decoy_partition", "matched": False, "labels": {},
                "expected": {"active_total": "9007199254740992", "native": 2**53, "shape": [True]},
                "observed": {"active_total": "9007199254740993", "native": 2**53 + 1, "shape": {"0": 1}},
                "exact_amount_paths": ["/active_total"]}
        ledger = {"id": "legacy", "input": {"batch": [{"id": "row"}]},
                  "output": {"active_total": 0.3, "partitions": {"x": 0.1, "y": 0.2},
                             "records": [{"id": "row"}]}, "perturbations": [diff]}
        table = {"id": "table", "input": {"sections": []},
                 "output": {"source_section": "reported"}, "perturbations": [dict(diff, kind="reorder_sections")]}
        candidate = {"evidence": [ledger, table], "receipt": {"verdict": "FAIL"}, "findings": []}
        case = {"title": "One", "candidate": candidate}
        for count in (0, 4, 5, 6):
            with self.subTest(count=count):
                self.assertEqual(len(_prepare_display({"cases": [case] * count})["cases"]), count)
        prepared, tables = _prepare_display({"cases": [case]})["cases"][0]["candidate"]["display"]
        self.assertEqual(prepared["buckets"]["total"], "0.3")
        self.assertTrue(prepared["buckets"]["matched"])
        self.assertEqual(prepared["lineage"]["records"], [{"id": "row"}])
        leaves = {leaf["path"]: leaf for leaf in prepared["perturbations"][0]["leaves"]}
        for path in ('$["active_total"]', '$["native"]'):
            self.assertEqual((leaves[path]["expected"], leaves[path]["observed"], leaves[path]["changed"]),
                             ("9007199254740992", "9007199254740993", True))
        self.assertIn('$["shape"][0]', leaves)
        self.assertIn('$["shape"]["0"]', leaves)
        self.assertEqual(set(tables), {"id", "perturbations"})
        self.assertEqual(tables["perturbations"][0]["kind"], "reorder_sections")
        with TemporaryDirectory() as temporary:
            html = Path(temporary) / "single.html"
            render_studio(candidate, html)
            payload = html.read_text(encoding="utf-8").split('id="payload">', 1)[1].split("</script>", 1)[0]
            self.assertEqual(json.loads(payload)["cases"][0]["candidate"]["display"], [prepared, tables])

    def test_studio_escapes_script_terminators_in_json(self):
        with TemporaryDirectory() as temporary:
            out = Path(temporary) / "studio.html"
            render_studio({"cases": [{"title": "</script><script>synthetic</script>"}]}, out)
            html = out.read_text(encoding="utf-8")
            self.assertNotIn("</script><script>synthetic", html)
            self.assertIn(r"\u003c/script>", html)

    def test_studio_renders_absolute_and_metamorphic_exact_types(self):
        key = "amount~/"
        expected = {"quote": {key: Decimal("0.1"), "other": "0.1", "currency": "</script>EUR"}}
        actual = {"quote": {key: "0.1", "other": Decimal("0.1"), "currency": "USD"}}
        findings = conservation_oracle({}, actual, {"output_equals": expected})
        absolute, = findings
        self.assertEqual(absolute["expected_exact_amount_paths"], ["/quote/amount~0~1"])
        self.assertEqual(absolute["actual_exact_amount_paths"], ["/quote/other"])
        projection = {"quote": None}
        _, diff = metamorphic_oracle(expected, actual, {"kind": "reorder_sections"}, {},
                                     projection=projection)
        self.assertFalse(diff["matched"])
        self.assertEqual(diff["observed_exact_amount_paths"], ["/quote/other"])
        candidate = {"receipt": {"verdict": "FAIL", "reason_codes": ["OUTPUT_EXPECTATION_MISMATCH"]},
                     "findings": findings, "evidence": [{"id": "absolute-only"}]}
        with TemporaryDirectory() as temporary:
            out = Path(temporary) / "studio.html"
            render_studio(candidate, out)
            html = out.read_text(encoding="utf-8")
            self.assertNotIn("</script>EUR", html)
            payload = html.split('id="payload">', 1)[1].split("</script>", 1)[0]
        rendered = json.loads(payload)["cases"][0]["candidate"]
        leaves = rendered["findings"][0]["projection"]["leaves"]
        self.assertEqual(rendered["display"], [{"id": "absolute-only", "perturbations": []}])
        self.assertEqual([(leaf["expected"], leaf["observed"], leaf["changed"]) for leaf in leaves],
                         [("0.1", '"0.1"', True), ('"</script>EUR"', '"USD"', True),
                          ('"0.1"', "0.1", True)])
        candidate["evidence"][0]["perturbations"] = [diff]
        display = _prepare_display({"cases": [{"candidate": candidate}]})["cases"][0]["candidate"]["display"]
        self.assertEqual(display[0]["perturbations"][0]["leaves"], leaves)


if __name__ == "__main__":
    unittest.main()
