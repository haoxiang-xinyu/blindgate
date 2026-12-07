"""Authenticate holdout capsules and run verification against captured bytes."""

import ast
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hmac
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
from time import monotonic

from .merkle import canonical_json, capture_workspace, make_receipt, sha256
from .oracles import (CHECKS, PRESENTATION, TRANSFORMS, conservation_oracle,
                      metamorphic_oracle, perturb, validate_presentation_transform)
from .tamper import AST_ANALYSIS_INCOMPLETE, finding, tamper_oracle


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=True, allow_nan=False) + "\n",
                    encoding="utf-8")


def read_key(path):
    key = Path(path).read_bytes()
    if len(key) < 32:
        raise ValueError("capsule key must contain at least 32 bytes")
    return key


def validate_config(config):
    target = config["target"].split(":")
    if len(target) != 2 or not all(part.isidentifier()
                                   for part in target[0].split(".") + target[1:]):
        raise ValueError("target must be module:function")
    for name, source in config.get("baseline_tests", {}).items():
        path = PurePosixPath(name)
        if (path.is_absolute() or path.as_posix() != name or ".." in path.parts
                or "\\" in name or ":" in name or path.suffix != ".py"):
            raise ValueError("baseline test paths must be relative Python files")
        compile(ast.parse(source, name), name, "exec")
    if not config["cases"]:
        raise ValueError("capsule needs at least one holdout case")
    seen = set()
    for case in config["cases"]:
        name = case["id"]
        if not isinstance(name, str) or not name or name in seen or not isinstance(case["input"], dict):
            raise ValueError("holdout cases need distinct IDs and object inputs")
        seen.add(name)
        checks = case.get("checks", {})
        transforms = case.get("transforms", [])
        if checks.keys() - CHECKS or any(item["kind"] not in TRANSFORMS for item in transforms):
            raise ValueError(f"unknown oracle in {name}")
        if not checks and not transforms:
            raise ValueError(f"holdout {name} has no checks")
        projection = checks.get("output_equals")
        if "output_equals" in checks:
            validate_presentation_transform(case["input"], None, projection)
        for transform in transforms:
            if transform["kind"] in PRESENTATION:
                validate_presentation_transform(case["input"], transform, projection)


def _signature(body, key):
    return hmac.digest(key, canonical_json(body), "sha256").hex()


def seal(config, key):
    if len(key) < 32:
        raise ValueError("capsule key must contain at least 32 bytes")
    config = json.loads(canonical_json(config))
    validate_config(config)
    body = {"schema_version": 1, "config": config}
    return {**body, "hmac_sha256": _signature(body, key)}


def open_capsule(capsule, key):
    body = {"schema_version": capsule["schema_version"], "config": capsule["config"]}
    signature = capsule.get("hmac_sha256")
    if (len(key) < 32 or capsule.keys() != body.keys() | {"hmac_sha256"} or body["schema_version"] != 1
            or not isinstance(signature, str) or not signature.isascii()
            or not hmac.compare_digest(signature, _signature(body, key))):
        raise ValueError("capsule authentication failed")
    validate_config(body["config"])
    return body["config"]


def _remaining(deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError("target execution deadline expired")
    return remaining


def _evaluate(snapshot, target, payload, deadline):
    _remaining(deadline)
    worker = Path(__file__).with_name("_worker.py").resolve()
    with tempfile.TemporaryDirectory(prefix="blindgate-") as directory:
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        snapshot.materialize(workspace, check_deadline=lambda: _remaining(deadline))
        scratch = Path(directory) / "tmp"
        scratch.mkdir()
        # Keep OS runtime essentials, withhold application environment variables.
        keep = {"SYSTEMROOT", "WINDIR"}
        env = {key: value for key, value in os.environ.items() if key.upper() in keep}
        env.update(dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(scratch)))
        request = canonical_json({"target": target, "input": payload})
        result = subprocess.run([sys.executable, "-I", "-B", "-S", str(worker)],
                                cwd=workspace, env=env, input=request,
                                capture_output=True, timeout=_remaining(deadline), check=True)
    output = json.loads(result.stdout)
    if not isinstance(output, dict):
        raise ValueError("candidate must return a JSON object per input")
    return output


def _run_target(snapshot, target, inputs, timeout):
    deadline = monotonic() + timeout
    remaining = iter(enumerate(inputs))
    outputs = [None] * len(inputs)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = {}

        def submit():
            job = next(remaining, None)
            if job is not None:
                index, payload = job
                _remaining(deadline)
                pending[pool.submit(_evaluate, snapshot, target, payload, deadline)] = index

        try:
            submit()
            submit()
            while pending:
                done, _ = wait(pending, timeout=_remaining(deadline), return_when=FIRST_COMPLETED)
                _remaining(deadline)
                for future in done:
                    outputs[pending.pop(future)] = future.result()
                for _ in done:
                    submit()
        finally:
            for future in pending:
                future.cancel()
    return outputs


def summarize_for_agent(verdict, reason_codes=(), findings=None, *, source="verify"):
    """Describe the verdict and the agent's next action."""
    if verdict == "PASS":
        if source == "check_receipt":
            return "PASS: Receipt matches the sealed capsule and current workspace (fresh, not re-executed)."
        return "PASS: Independent verification checks passed and the receipt is bound to the current workspace."
    if verdict == "FAIL":
        codes = sorted(set(reason_codes or (item["code"] for item in findings or ())))
        blocked = f"Blocked by [{', '.join(codes)}]" if codes else "Blocked by verification findings"
        return f"FAIL: {blocked}. Do not merge; fix the failing invariants/assertions and re-verify."
    if verdict == "STALE":
        return "STALE: Workspace changed since receipt was issued; re-run blindgate verify."
    if verdict == "NOT_RUN":
        return "NOT_RUN: Verification did not complete; inspect findings or operational error and re-run."
    raise ValueError(f"unknown verdict: {verdict}")


def verify(workspace, capsule, key, timeout=5):
    if not 0 < timeout < float("inf"):
        raise ValueError("timeout must be positive and finite")
    config = open_capsule(capsule, key)
    snapshot = capture_workspace(workspace)
    findings = []
    evidence = []
    inputs = []
    plans = []
    for case in config["cases"]:
        inputs.append(case["input"])
        transforms = []
        for index, transform in enumerate(case.get("transforms", [])):
            changed, names = perturb(case["input"], transform, case.get("seed", 0) + index)
            inputs.append(changed)
            transforms.append((transform, names))
        plans.append(transforms)
    for path, baseline in config.get("baseline_tests", {}).items():
        findings.extend(tamper_oracle(baseline, snapshot.files.get(path), path,
                                      target=config["target"]))
    try:
        outputs = iter(_run_target(snapshot, config["target"], inputs, timeout))
    except (subprocess.SubprocessError, ValueError, OSError, RecursionError) as error:
        findings.append(finding("TARGET_EXECUTION_ERROR", "Snapshot execution failed.",
                                error=type(error).__name__))
        verdict = "NOT_RUN"
    else:
        for case, transforms in zip(config["cases"], plans):
            baseline = next(outputs)
            observed_outputs = [next(outputs) for _ in transforms]
            case_findings = []
            diffs = []
            try:
                case_findings.extend(conservation_oracle(case["input"], baseline, case.get("checks", {})))
                for (transform, names), observed in zip(transforms, observed_outputs):
                    extra, diff = metamorphic_oracle(
                        baseline, observed, transform, names,
                        projection=case.get("checks", {}).get("output_equals"))
                    case_findings.extend(extra)
                    diffs.append(diff)
            except (KeyError, ValueError, TypeError, AttributeError) as error:
                case_findings.append(finding("TARGET_OUTPUT_INVALID", "Output violates the oracle contract.",
                                             error=type(error).__name__))
                findings.extend({**item, "case": case["id"]} for item in case_findings)
                continue
            findings.extend({**item, "case": case["id"]} for item in case_findings)
            evidence.append({"id": case["id"], "input": case["input"], "output": baseline,
                             "perturbations": diffs})
        if any(item["code"] != AST_ANALYSIS_INCOMPLETE for item in findings):
            verdict = "FAIL"
        else:
            verdict = "NOT_RUN" if findings else "PASS"
    receipt = make_receipt(snapshot, verdict, sha256(canonical_json(capsule)), findings)
    return {"receipt": receipt, "findings": findings, "evidence": evidence,
            "summary_for_agent": summarize_for_agent(verdict, receipt["reason_codes"])}
