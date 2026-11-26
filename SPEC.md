# BlindGate Specification (v0.1.0)

> **Tagline**: Zero-Trust Adversarial Referee & Metamorphic Proof Harness for Coding Agents.  
> **Core Insight**: Unit tests written or seen by the same coding agent suffer from *Phantom Passes* — totals match while entity lineage silently corrupts, fixtures get overfitted, assertions get weakened, or passing logs belong to stale git trees. `BlindGate` separates **Public Spec** from **Sealed Holdout & Metamorphic Oracles**, executes verification inside an ephemeral isolated snapshot, and emits a **Git-Tree-Bound Cryptographic Verdict Receipt (`PASS | FAIL | NOT_RUN | STALE`)** plus an interactive single-file visual studio.

## 1. Design Principles
- **Pure Python 3.11+ Standard Library Core**: Zero mandatory third-party pip dependencies so any developer or CI runner can run `python -m blindgate` out of the box in `<2s`.
- **Three-Pillar Independent Verification**:
  1. **AST Tamper Guard (`tamper_oracle`)**: Compares baseline vs. candidate Python test files via `ast` to flag removed `test_*` functions, added `skip`/`xfail` decorators, reduced `assert` count, or tautological assertions (`assert True`).
  2. **Conservation & Bijective Lineage Oracle (`conservation_oracle`)**: Declaratively verifies stateful/ledger/domain outputs on:
     - `total_conservation`: aggregate invariant across records;
     - `bucket_conservation`: per-partition sum invariants (`sum(partitions.values()) == active_total`);
     - `bijective_invalidation`: every record transitioning from `active -> voided/superseded` MUST carry a non-null `superseded_by` ID pointing to a distinct, valid record introduced in the current batch (no silent/ambiguous orphan invalidation; ambiguous matches must remain `pending_review` rather than silently voiding an existing confirmed record);
     - `identity_preservation`: existing confirmed partition assignments must not be wiped when unrelated batches are imported.
  3. **Metamorphic Perturbation Oracle (`metamorphic_oracle`)**: Automatically runs the candidate target under deterministic seed-driven transformations invisible to the coding agent:
     - `permute_labels`: bijectively renames entity/plan/player identifiers (`Plan_A` -> `Entity_9f3a`, etc.) and verifies isomorphic output partitions;
     - `shuffle_order`: permutes input event order for commutative batches (e.g., morning vs. afternoon unlinked records) to expose order-dependent silent drops;
     - `inject_decoy_partition`: appends unrelated symbol/tenant records and verifies zero cross-talk on existing entities.
- **Git-Tree Cryptographic Verdict Receipt**:
  - Computes a deterministic `workspace_digest` combining `git rev-parse HEAD` (if git repo) + SHA-256 Merkle manifest of all tracked & untracked project files (excluding `.blindgate/runs` and `__pycache__`).
  - Verdict strictly one of: `PASS`, `FAIL`, `NOT_RUN`, `STALE`.
  - `blindgate check-receipt <receipt.json>` re-hashes the workspace; if any source byte changed after verification, returns `STALE` (exit code 2).

## 2. Package Layout (`D:\techlab\spaces\blindgate`)
```text
blindgate/
  SPEC.md
  README.md                  # Bilingual (EN + 中文) crisp open-source README with quickstart & architecture
  LICENSE                    # MIT License
  pyproject.toml             # Zero-dep packaging, console_scripts: blindgate = blindgate.cli:main
  blindgate/
    __init__.py
    merkle.py                # Deterministic workspace & git-tree Merkle hashing + receipt freshness check
    tamper.py                # Python AST test-tamper & assertion-weakening detector
    oracles.py               # Conservation, bijective invalidation lineage, and metamorphic perturbation engine
    vault.py                 # Seal blind capsule (HMAC-SHA256 + canonical JSON) & run isolated temp-dir verification
    studio.py                # Generates standalone zero-dep interactive HTML dashboard (blindgate-studio.html)
    mcp_server.py            # JSON-RPC 2.0 stdio MCP server exposing blindgate_seal, blindgate_verify, blindgate_check_receipt, blindgate_studio
    cli.py                   # CLI: seal, verify, check-receipt, studio, benchmark, mcp
  benchmarks/                # 4 reproducible synthetic real-world Coding Agent failure benchmarks
    run_benchmarks.py        # Runs all 4 buggy vs. fixed pairs and outputs benchmark-summary.json + HTML studio
    b01_lineage_invalidation/ # Aggregate total=10 looks right or plausible, but confirmed attribution wiped / morning record ambiguously voided
    b02_pot_conservation/     # Multi-seat chip side-pot split passes 3-player happy path, drifts under seat permutation & tie
    b03_channel_dedup/        # Multi-channel payment CSV import drops legitimate same-minute coffee purchase
    b04_assertion_tamper/     # Simulated rogue coding agent patch that weakens test assert & hardcodes "Plan_Alpha"
  tests/
    test_blindgate.py        # Comprehensive unit + end-to-end + MCP protocol stdio roundtrip tests
```

## 3. Acceptance Criteria
1. `python -m unittest discover -s tests -v` passes 100%.
2. `python -m blindgate benchmark --out dist/` runs all 4 synthetic benchmark pairs (`buggy_agent_patch` vs `clean_fix_patch`), proving:
   - Naive visible unit tests pass `4/4` buggy agent patches (false pass rate 100% on subtle bugs);
   - `BlindGate` catches `4/4` buggy patches (`FAIL` with exact oracle reason codes: `ORPHAN_INVALIDATION`, `ORDER_SENSITIVITY`, `LINEAGE_WIPED`, `CONSERVATION_DRIFT`, `METAMORPHIC_LABEL_FAIL`, `AST_ASSERTION_WEAKENED`) AND passes `4/4` clean fixes (`0` false positives), in `<3s` total runtime!
3. Modifying a single byte in a verified target immediately causes `python -m blindgate check-receipt` to report `STALE`.
4. `python -m blindgate mcp` cleanly handles `initialize`, `tools/list`, and `tools/call` over JSON-RPC 2.0 stdio.
5. `dist/blindgate-studio.html` is a self-contained single HTML file (dark editorial aesthetic, zero CDN dependency) allowing interactive inspection of every benchmark case, lineage graph diff, metamorphic perturbation diff, and receipt hash chain.
