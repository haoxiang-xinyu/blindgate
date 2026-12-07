# BlindGate

BlindGate AI-Native v0.2.0 independently checks coding-agent patches with authenticated holdouts, metamorphic tests, and workspace-bound receipts. It runs on Python 3.11+ with no runtime dependencies. Git is optional.

## English

```sh
python -m unittest discover -s tests -v
python -m blindgate benchmark --out dist/
```

`dist/benchmark-summary.json` contains the visible test results, exact reason codes, oracle evidence, and receipts for five synthetic cases. The benchmark uses public demonstration capsules and runs the same verifier used by the CLI and MCP. v0.2.0 removes HTML Studio. Use the JSON reports to inspect evidence.

| Synthetic case | What the independent verifier detects |
| --- | --- |
| Ledger reimport | `ORPHAN_INVALIDATION`, `LINEAGE_WIPED` |
| Side-pot settlement | `CONSERVATION_DRIFT`, `ORDER_SENSITIVITY` |
| Payment-channel deduplication | `CONSERVATION_DRIFT`, `ORDER_SENSITIVITY` |
| Assertion tamper | `AST_ASSERTION_WEAKENED`, `METAMORPHIC_LABEL_FAIL` |
| GAAP revenue extraction | `LABEL_VARIANT_SENSITIVITY`, `SECTION_ORDER_SENSITIVITY` |

Each benchmark's `test_visible.py` is its public baseline. The `buggy_agent_patch/` and `clean_fix_patch/` directories are complete, runnable candidate snapshots. `capsule.json` supplies the synthetic holdouts and expected reason codes. The release check requires all five exact verdict pairs and a CLI wall time under five seconds.

### Verify your own workspace

A candidate exposes a synchronous `solve(payload)` function that accepts and returns JSON objects. For example, a synthetic payout function in `solution.py` can return `{"active_total": 9, "partitions": {"Seat_A": 9}}` for a single nine-chip seat. A matching private holdout file might contain:

```json
{
  "target": "solution:solve",
  "cases": [{
    "id": "single-seat",
    "input": {"seats": [{"id": "Seat_A", "chips": 9}]},
    "checks": {"total_conservation": 9, "bucket_conservation": {"Seat_A": 9}},
    "seed": 42,
    "transforms": [{"kind": "permute_labels", "labels": ["Seat_A"]}]
  }]
}
```

```sh
python -c "from pathlib import Path; import secrets; Path('referee.key').write_bytes(secrets.token_bytes(32))"
python -m blindgate seal holdout.json --key-file referee.key --out capsule.json
python -m blindgate verify capsule.json --workspace candidate --key-file referee.key --out receipt.json --report report.json
python -m blindgate check-receipt receipt.json --workspace candidate --json
```

Run these commands from a directory containing `candidate/` and the referee files. Keep the key, capsule and private configuration outside the candidate workspace. Use distinct output paths outside it or under its excluded `.blindgate/runs/` directory. The verify command checks for aliases and publishes each JSON file with an atomic replacement. Restrict access to reports that contain holdout evidence.

- **AST guard** compares optional `baseline_tests` entries mapping candidate-relative Python paths to original source text. It compares executable assertions, checks for skipped or swallowed assertions and changed predicates, and detects newly mocked target bindings within supported test scopes.
- **Conservation and lineage** check the expected `active_total`, the sum of `partitions` (use `null` for sum-only), and optional `records` containing unique `id`, `status`, `partition`, and any `superseded_by`. Lineage checks use input `before` and `batch`. Set `bijective_invalidation` to `{}` for successor checks or provide an `ambiguous` map of new IDs to possible prior IDs. `identity_preservation` preserves existing active records' confirmed partition assignments and takes a list of IDs that must also stay active.
- **Metamorphic checks** use the case seed. `permute_labels` renames the exact configured strings and compares isomorphic output. `shuffle_order` shuffles a list field (default `batch`). `inject_decoy_partition` appends the configured `records` and compares original entities after removing the configured `partition` and decoy IDs.
- **Output projections** use `checks.output_equals` to require specific top-level output fields. `reorder_sections` changes the order of a section array by ID. `vary_row_labels` changes display labels in one section. Both compare only the projected fields. Amount comparisons use exact decimal values. Comparison evidence uses side-specific JSON Pointers to identify exact decimal strings, including projected decoy totals.
- **Receipts** bind Git HEAD when present, the Merkle root of the working files, and the capsule digest. The snapshot walks live regular files, including ignored files and files inside nested checkouts. Changing one captured byte makes an issued receipt stale. The verifier excludes Git metadata, `__pycache__`, and `.blindgate/runs`. The receipt digest is an integrity checksum. Keep the referee-issued receipt in trusted storage for provenance.

The capsule uses HMAC-SHA256 for authentication; confidentiality comes from keeping it in the referee environment. Each baseline and perturbation runs once in a fresh interpreter with its own workspace and temporary directory. At most two evaluations run concurrently under one execution deadline. Run untrusted code only in an environment with its own OS-level isolation and restricted access to referee material.

`verify` reports include a top-level `summary_for_agent` alongside `receipt`, `findings`, and `evidence`. Use the full report on stdout or read the file written by `--report`. With `--report`, stdout contains the standalone receipt. `check-receipt` prints a plain verdict by default. Add `--json` for `verdict` and `summary_for_agent`. Both commands use exit codes `0 PASS`, `1 FAIL`, `2 STALE`, and `3 NOT_RUN` (also used for operational errors).

`python -m blindgate mcp` serves three tools over newline-delimited UTF-8 JSON-RPC stdio: `blindgate_seal`, `blindgate_verify`, and `blindgate_check_receipt`. All three include `summary_for_agent` in their payloads when the tool completes. `blindgate_verify` requires string paths `workspace`, `capsule`, and `key_file`, and accepts an optional positive finite numeric `timeout` in seconds (default `5.0`). Requests have a 1 MiB frame limit. Tools become available after initialization. Batch frames are accepted for the negotiated 2025-03-26 protocol.

Load the bundled [BlindGate Agent Skill](skills/blindgate/SKILL.md) for the CLI workflow and stdio MCP configuration. Installing via `pip install .` provides the `blindgate` command and places the skill under `share/blindgate/skills/blindgate/` in the installation prefix.

## 中文

BlindGate AI-Native v0.2.0 用经认证的私有样例、变形测试和工作区回执，独立检查编码代理生成的补丁。运行需要 Python 3.11+，无额外运行时依赖，Git 可选。

```sh
python -m unittest discover -s tests -v
python -m blindgate benchmark --out dist/
```

v0.2.0 移除了 HTML Studio。五个合成案例的公开测试结果、原因码、检查证据及 Merkle 回执保存在 `dist/benchmark-summary.json`。

五个案例覆盖账本重复导入、筹码边池结算、支付渠道去重、断言弱化和 GAAP 收入抽取。基准要求五个缺陷版本均通过公开测试、均被独立验证拦截，五个修复版本全部通过，完整命令耗时低于 5 秒。每组都包含公开测试、缺陷版本、修复版本和独立样例配置。

将同步入口声明为 `模块:函数`，约定输入输出均为 JSON 对象。参考上面的筹码示例，先用 `seal` 认证私有配置，再用 `verify` 校验候选目录。AST 检查识别跳过测试、断言不可达、异常被捕获、谓词退化和新增目标 mock。守恒与诱饵比较使用精确金额。通过 `checks.output_equals` 指定输出字段后，可分别改变报表分区顺序与指定分区的行标签。任何受检文件的字节变动都会影响回执的新鲜度，`check-receipt` 对过期回执返回 `STALE`（退出码 2）。

密钥 `referee.key`、胶囊 `capsule.json` 和私有样例应放在受检目录之外。HMAC 用于验证配置完整性与来源，保密依赖裁判环境的访问限制。每次基线和变形求值各用一个新解释器和私有临时目录，最多同时运行两次，并共用一个执行时限。运行不可信代码需要操作系统级隔离。验证输出使用不同路径，放在受检目录以外或其 `.blindgate/runs/` 下。回执由可信裁判环境保存，包含私有样例的报告按可见范围分发。

`verify` 的完整报告在顶层提供 `summary_for_agent`，可从标准输出或 `--report` 指定的文件读取。指定 `--report` 时，标准输出为独立回执。回执检查默认输出纯文本判定，运行 `check-receipt --json` 可得到包含 `verdict` 和 `summary_for_agent` 的 JSON。两个命令均使用退出码 `0 PASS`、`1 FAIL`、`2 STALE` 和 `3 NOT_RUN`，运行错误也使用退出码 3。

`python -m blindgate mcp` 通过 UTF-8 stdio 提供 `blindgate_seal`、`blindgate_verify` 和 `blindgate_check_receipt`。三个工具正常完成后均返回 `summary_for_agent`。`blindgate_verify` 需要字符串路径 `workspace`、`capsule` 和 `key_file`，可选参数 `timeout` 为有限正数，单位为秒，默认 5.0。初始化后启用工具，单个请求帧上限为 1 MiB，协商为 2025-03-26 时支持批处理。

随附的 [BlindGate Agent Skill](skills/blindgate/SKILL.md) 提供 CLI 流程和 MCP 配置。项目采用 MIT 许可证。
