# BlindGate

BlindGate v0.1.0 independently checks coding-agent patches with authenticated holdouts, metamorphic tests, and workspace-bound receipts. It runs on Python 3.11+ with no runtime dependencies. Git is optional.

## English

```sh
python -m unittest discover -s tests -v
python -m blindgate benchmark --out dist/
```

Open `dist/blindgate-studio.html` to inspect the four synthetic cases offline. `dist/benchmark-summary.json` contains the visible test results, exact reason codes, oracle evidence, and receipts. The benchmark uses public demonstration capsules and runs the same verifier used by the CLI and MCP.

| Synthetic case | What the independent verifier detects |
| --- | --- |
| Ledger reimport | `ORPHAN_INVALIDATION`, `LINEAGE_WIPED` |
| Side-pot settlement | `CONSERVATION_DRIFT`, `ORDER_SENSITIVITY` |
| Payment-channel deduplication | `CONSERVATION_DRIFT`, `ORDER_SENSITIVITY` |
| Assertion tamper | `AST_ASSERTION_WEAKENED`, `METAMORPHIC_LABEL_FAIL` |

Each benchmark's `test_visible.py` is its public baseline. The `buggy_agent_patch/` and `clean_fix_patch/` directories are complete, runnable candidate snapshots. `capsule.json` supplies the synthetic holdouts and expected reason codes. Timing and verdicts come from each run.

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
python -m blindgate check-receipt receipt.json --workspace candidate
python -m blindgate studio report.json --out studio.html
```

Run these commands from a directory containing `candidate/` and the referee files. Keep the key, capsule and private configuration outside the candidate workspace. Put generated outputs outside it or under its excluded `.blindgate/runs/` directory. A report and Studio HTML contain holdout evidence, so share them according to who should see the holdout.

- **AST guard** compares optional `baseline_tests` entries mapping candidate-relative Python paths to original source text. It flags missing tests, added skip/xfail markers, and common assertion weakening patterns.
- **Conservation and lineage** check the expected `active_total`, the sum of `partitions` (use `null` for sum-only), and optional `records` containing unique `id`, `status`, `partition`, and any `superseded_by`. Lineage checks use input `before` and `batch`. Set `bijective_invalidation` to `{}` for successor checks or provide an `ambiguous` map of new IDs to possible prior IDs. `identity_preservation` preserves existing active records' confirmed partition assignments and takes a list of IDs that must also stay active.
- **Metamorphic checks** use the case seed. `permute_labels` renames the exact configured strings and compares isomorphic output. `shuffle_order` shuffles a list field (default `batch`). `inject_decoy_partition` appends the configured `records` and compares original entities after removing the configured `partition` and decoy IDs.
- **Receipts** bind Git HEAD when present, the Merkle root of the working files, and the capsule digest. Changes to tracked or untracked files affect freshness. The verifier excludes Git metadata, `__pycache__`, and `.blindgate/runs`. The receipt digest is an integrity checksum. Keep the referee-issued receipt in trusted storage for provenance.

The capsule uses HMAC-SHA256 for authentication; confidentiality comes from keeping it in the referee environment. Candidate code runs in a disposable copied workspace with a separate Python process and a timeout. Run untrusted code only in an environment with its own OS-level isolation and restricted access to referee material.

`verify` and `check-receipt` use exit codes `0 PASS`, `1 FAIL`, `2 STALE`, and `3 NOT_RUN` (also used for operational errors). `python -m blindgate mcp` serves the seal, verify, check-receipt and studio tools over newline-delimited JSON-RPC stdio. Package installation via `pip install .` also provides the `blindgate` command.

## 中文

BlindGate v0.1.0 用经认证的私有样例、变形测试和工作区回执，独立检查编码代理生成的补丁。运行需要 Python 3.11+，无额外运行时依赖，Git 可选。

```sh
python -m unittest discover -s tests -v
python -m blindgate benchmark --out dist/
```

双击 `dist/blindgate-studio.html`，即可离线切换四个合成案例，查看公开测试与裁判结果、记录继承关系、分桶余额、变形前后的差异及 Merkle 回执。机器可读结果保存在 `dist/benchmark-summary.json`。

四个案例分别覆盖账本重复导入导致的归属丢失与错误作废、筹码边池的余数与顺序错误、支付渠道误去重，以及断言弱化与标签硬编码。每组都包含公开测试、缺陷版本、修复版本和独立样例配置。

将同步入口声明为 `模块:函数`，约定输入输出均为 JSON 对象。参考上面的筹码示例，先用 `seal` 认证私有配置，再用 `verify` 校验候选目录。AST 检查比较原始测试与候选测试；守恒检查核对总额、分桶、替代记录与已确认归属；变形检查通过固定种子重命名标签、调整事件顺序或加入无关记录。任何受检文件的字节变动都会影响回执的新鲜度，`check-receipt` 对过期回执返回 `STALE`（退出码 2）。

密钥与私有样例应放在受检目录之外。HMAC 用于验证配置完整性与来源，保密依赖裁判环境的访问限制。临时副本和独立进程用于隔离工作目录；运行不可信代码需要操作系统级隔离。回执由可信裁判环境保存，包含私有样例的报告与 HTML 按可见范围分发。

`python -m blindgate mcp` 通过 stdio 提供封存、验证、回执检查和 Studio 渲染四个工具。项目采用 MIT 许可证。
