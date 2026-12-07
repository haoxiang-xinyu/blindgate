---
name: blindgate
description: Run BlindGate when independently verifying a coding-agent patch, checking a workspace-bound receipt before merge, or running the BlindGate benchmark.
---

# BlindGate

BlindGate verifies a candidate with independent authenticated holdouts, metamorphic checks, and an AST tamper guard for baseline tests. Its receipts bind the verdict to the candidate workspace and capsule. Use Python 3.11+.

## CLI

Run from a referee directory that contains the candidate as a subdirectory. Keep `referee.key`, `capsule.json`, and the private holdout configuration outside the candidate workspace. Keep the issued receipt in trusted referee storage. Run untrusted candidate code with OS-level isolation and restricted access to referee files.

```sh
python -m blindgate seal holdout.json --key-file referee.key --out capsule.json
python -m blindgate verify capsule.json --workspace candidate --key-file referee.key --out receipt.json --report report.json
python -m blindgate check-receipt receipt.json --workspace candidate --json
python -m blindgate benchmark --out dist/
```

Use an existing referee key or generate one in the referee directory with `python -c "from pathlib import Path; import secrets; Path('referee.key').write_bytes(secrets.token_bytes(32))"` before sealing a new capsule.

Read the verdict and `summary_for_agent` from the JSON receipt check. The verification report also includes `summary_for_agent`, with details in `findings` and `evidence`. The benchmark writes synthetic results to `dist/benchmark-summary.json`.

| Verify and receipt check exit code | Action |
| --- | --- |
| `0 PASS` | Confirm the receipt is fresh immediately before merging. |
| `1 FAIL` | Block the merge. Fix the failed checks and verify again. |
| `2 STALE` | Verify the current workspace and check the new receipt. |
| `3 NOT_RUN` | Inspect findings or stderr, resolve the run error, and retry. |

## Stdio MCP

```json
{
  "mcpServers": {
    "blindgate": {
      "command": "python",
      "args": ["-m", "blindgate", "mcp"]
    }
  }
}
```

Launch MCP from an environment where Python can import BlindGate. Use `blindgate_seal`, `blindgate_verify`, and `blindgate_check_receipt` for the referee workflow. The verify tool accepts a positive finite numeric `timeout` in seconds and defaults to 5.0. Read `summary_for_agent` from each completed tool payload and use the receipt verdict for the merge decision.
