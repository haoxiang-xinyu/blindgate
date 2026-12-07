# BlindGate Specification / 技术规格 (AI-Native v0.2.0)

## Verification contract / 验证约定

BlindGate uses Python 3.11+ standard library at runtime. Git is optional. The authenticated schema remains `{"schema_version":1,"config":...,"hmac_sha256":...}`. The signed config specifies a synchronous `module:function` accepting and returning JSON objects, baseline sources, and ordered holdouts.

Each baseline and perturbation receives only its own input. The verifier captures the workspace once, then materializes the same bytes into a private workspace and launches a fresh `python -I -B -S` interpreter for each evaluation. Up to two evaluations run concurrently within a single monotonic execution deadline that includes materialization. Results retain input order. Worker failures produce `TARGET_EXECUTION_ERROR` and `NOT_RUN`. An object missing required oracle fields produces `TARGET_OUTPUT_INVALID` for that case.

Materialization checks the shared deadline between filesystem operations and writes of up to 1 MiB. An in-flight filesystem call and temporary-directory cleanup may extend beyond the deadline.

运行时仅依赖 Python 3.11+ 标准库，Git 可选，签名胶囊沿用 v1。每次基线和变形求值使用相同快照的独立副本、新解释器及私有临时目录。最多两次求值并行，共用一个单调时钟时限，结果按输入顺序核对。

## Oracles / 独立检查

- `baseline_tests` maps workspace-relative Python paths to signed source. The AST guard compares reachable assertions, expected operands, and failure propagation within supported control flow. It tracks runtime and decorated skips, expected-failure markers, and target mocks in supported test and setup scopes. Codes are `AST_TEST_INVALID`, `AST_TEST_REMOVED`, `AST_TEST_SKIPPED`, `AST_ASSERTION_WEAKENED`, and `AST_TARGET_MOCKED`. Budget exhaustion records `AST_ANALYSIS_INCOMPLETE` alongside confirmed findings. If the holdouts complete, confirmed failures yield `FAIL` and incomplete analysis alone yields `NOT_RUN`.
- Existing checks cover total and bucket conservation, unique active successors for invalidations, and confirmed identity preservation. Existing transforms rename entities, shuffle events, or inject a decoy partition. Finite amounts compare as exact rationals from integers, decimal values, or the decoded float's decimal spelling. Comparison evidence preserves exact decimal strings with side-specific JSON Pointers in `expected_exact_amount_paths` and either `observed_exact_amount_paths` for a perturbation or `actual_exact_amount_paths` for a projection mismatch.
- `checks.output_equals` maps required top-level keys to reference JSON values. Object key sets and array order are significant. Numbers use exact comparison and booleans retain their JSON type. An absolute mismatch reports `OUTPUT_EXPECTATION_MISMATCH`.
- `reorder_sections` takes `field` and a different `order` containing each section ID exactly once. `vary_row_labels` takes `field`, `section_id`, and a nonempty `labels` mapping from uniquely matched source labels to distinct replacements. Sections have unique string IDs and row arrays. The label edit affects only the selected section and must preserve unambiguous labels. Both transforms require `output_equals` and compare its projected fields against the baseline, reporting `SECTION_ORDER_SENSITIVITY` or `LABEL_VARIANT_SENSITIVITY`.

AST 检查比较断言是否执行、检查的值及失败能否传播，同时识别测试跳过和目标替换。金额以精确有理数比较，诱饵差异中的派生金额用带路径标注的十进制文本表示。报表分区重排和行标签变体只比较 `output_equals` 指定的字段。

## Receipts and interfaces / 回执与接口

The Merkle manifest hashes live regular files by relative path and raw bytes, including ignored files and nested worktrees. It excludes Git metadata, `__pycache__` and the root `.blindgate/runs` subtree. The receipt binds the manifest, optional enclosing Git HEAD and capsule digest. Stage-only changes preserve freshness when HEAD and working bytes stay the same. A captured byte change or deletion makes a receipt stale. Unsupported links, concurrent file changes detected during capture, and Git read errors surface as operational errors.

CLI verify requires distinct destinations outside the workspace or below the excluded runs subtree. Existing aliases of the key, capsule or another output are rejected, as are output paths that contain one another. Each JSON artifact is atomically replaced. CLI diagnostics use the interpreter's standard error encoding. `verify` and `check-receipt` use exit codes `0 PASS`, `1 FAIL`, `2 STALE`, `3 NOT_RUN` or operational error.

The verification report adds a deterministic top-level `summary_for_agent`. Failure summaries list receipt reason codes when available. The receipt schema and digest input retain their v1 contract. CLI `verify` emits the full report on stdout by default. With `--report`, it writes the full report to the given path and emits the standalone receipt on stdout. `check-receipt` emits a plain verdict by default, with `--json` emitting an object with `verdict` and `summary_for_agent`.

`python -m blindgate mcp` serves newline-delimited binary UTF-8 JSON-RPC over stdio with LF or CRLF and a 1 MiB request limit. Tools become available after `initialize` and `notifications/initialized`. The negotiated 2025-03-26 protocol also accepts request batches. The server exposes exactly three tools.

| Tool | Required string arguments | Optional arguments | Payload |
| --- | --- | --- | --- |
| `blindgate_seal` | `config`, `key_file`, `out` | | Capsule path and agent summary |
| `blindgate_verify` | `workspace`, `capsule`, `key_file` | `timeout` in seconds (default `5.0`) | Verification report with agent summary |
| `blindgate_check_receipt` | `receipt`, `workspace` | | Verdict and agent summary |

`timeout` consumes a positive finite JSON number. Invalid arguments, including booleans and unknown keys, return JSON-RPC error `-32602` for syntactically valid requests. Successful tool payloads expose `summary_for_agent`.

v0.2.0 removes HTML Studio. Evidence is available in verification JSON reports and `dist/benchmark-summary.json`. The bundled [Agent Skill](skills/blindgate/SKILL.md) describes the CLI workflow and MCP setup.

回执绑定现场文件原始字节、可选 Git HEAD 和胶囊摘要。单字节变更返回 `STALE`。CLI 检查输出路径并原子写入。验证报告的顶层和 `check-receipt --json` 均提供 `summary_for_agent`。MCP 以 UTF-8 按行传输，初始化后开放三个工具，验证工具支持可选执行时限 `timeout`。v0.2.0 移除了 HTML Studio，检查证据保存在 JSON 中。

The referee keeps the key, capsule and issued receipt in trusted storage. Worker code runs with the caller's OS privileges. Use an external isolation boundary for untrusted candidates and keep the path-based MCP service within the referee environment.

## Release checks / 发布验收

1. `python -m unittest discover -s tests -v` verifies execution isolation, test integrity, exact amounts, receipt freshness, CLI output placement, and binary MCP.
2. `python -m blindgate benchmark --out dist/` must finish in under 5.0 seconds from process launch to exit, including the JSON artifact write. Each buggy candidate passes its visible tests and fails with exactly the configured codes. Each clean candidate passes both.

The unittest suite measures the benchmark process wall time for the release gate. The CLI and summary report `evaluation_seconds` for in-process evaluation before artifact generation. The summary's `passed` field reports the verdict checks.

| Pair | Exact buggy reason codes |
| --- | --- |
| b01 Ledger invalidation | `LINEAGE_WIPED`, `ORPHAN_INVALIDATION` |
| b02 Pot conservation | `CONSERVATION_DRIFT`, `ORDER_SENSITIVITY` |
| b03 Channel deduplication | `CONSERVATION_DRIFT`, `ORDER_SENSITIVITY` |
| b04 Assertion tamper | `AST_ASSERTION_WEAKENED`, `METAMORPHIC_LABEL_FAIL` |
| b05 GAAP section order | `LABEL_VARIANT_SENSITIVITY`, `SECTION_ORDER_SENSITIVITY` |

五组缺陷版本均通过公开测试、均命中配置中的精确原因码，五组修复版本全部通过。计时包含进程启动及 JSON 产物的写入。
