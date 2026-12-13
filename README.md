# Indra (Origo Labs) v1.8.0-rc.1

MIT open-source, local-first, self-healing AI agent operating harness for Windows x64.

Watch the 3-minute demo: https://youtu.be/VaGPMDl_C1Q?si=ZFUnSe6nXm66lEL0

Proof: [EVIDENCE.md](EVIDENCE.md) | [CHANGELOG_PHASES_1_4C.md](CHANGELOG_PHASES_1_4C.md) | [docs/ORCHESTRATION_MOAT.md](docs/ORCHESTRATION_MOAT.md) | [Release v1.8.0-rc.1](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v1.8.0-rc.1) | [Handbook](https://Artyfowl1710.github.io/indra_Origo-Labs/)

Indra runs on your machine, inspects a project folder you grant it, and shows every proposed action, file change, test result, and audit record before anything is applied. Hosted models and local inference servers are both first-class: nothing leaves the machine unless you configure a remote endpoint.

## Verified Telemetry and Proof

| Metric | Measured value | How verified |
| --- | --- | --- |
| Local tool dispatch | 0.08s - 0.09s (approx. 4 ms local HTTP) | timed `ls`/`curl` against loopback server |
| Cloud round-trip | 0.54s to OpenRouter (DNS 0.048s, connect 0.124s) | timed HTTPS probe, HTTP 200 |
| Live logged usage | $1.23 total across 1.90M tokens (43 sessions, 838 messages, 10 models) | read-only query of local `state.db` usage rollup |
| Automated harness tests | 60/60 targeted tests passing in 4.611s (1 skipped) | `python -m unittest` (see Quickstart) |
| Regression gate | bench gate auto-rejected 4 weak local models (`keep=False`, stayed propose-only) | `bench.py` threshold: gain >= +10%, regression <= 5% |
| Live $0-model recovery | recovered from 3 dropped `write_file` calls via 4 chunked appends (15,689 bytes, HTTP 200) | file size + HTTP probe after chunked writes |

All numbers above are from local logs and test runs on the development machine. There are no invented users, benchmarks, or compliance claims in this table.

## Core Harness Architecture

- **Phase 1 Reliability:** payload validation with schema-diff errors and chunking hints, per-session circuit breaker after 2 identical failures, opt-in workspace docs seeding, and an Auto-Evidence engine that emits SHA-256 file hashes, exit codes, latency split, and token/cost receipts on every run.
- **Phase 2 Guarded Self-Upgrade:** friction telemetry over `state.db`, one concrete proposal per run, sandboxed before/after benchmarking, human-in-the-loop approval gate, snapshot rollback, and signed audit events. Propose-only by default; curator consolidation is diff-approved (`propose`) or off.
- **Phase 3 Orchestration:** parallel read-only subagents plus cron scheduling, Telegram/Slack/Desktop ingress, fan-out with per-child budgets, Auto-Evidence verification, and delivery back to the originating chat with a cost receipt.
- **Phase 4A Session Continuity and Non-Thinking Models:** provider-neutral history sanitizer strips foreign reasoning on model switch and on session hydration (thinking-to-thinking and thinking-to-non-thinking), same-session resume from `state.db` after dashboard restart, reasoning params gated behind a default-False capability flag, and trusted workspace source prefixes for `read_file` after credential denies.
- **Phase 4C Local Org RBAC RAG:** one shared SQLite FTS5/BM25 index over the org codebase/docbase (zero duplication), per-path tiers (`read_allowed`, `execute_without_view` with column projection so raw restricted text never enters context, `denied` excluded at SQL level), and session-scoped `personal_temp/<session_id>/` documents that other sessions cannot retrieve. Configure tiers live via `GET/POST /api/rag/acl`.

## Repo Layout and Quickstart

```
app/                  FastAPI workstation (agent loop, RAG engine, tools, evidence)
indra/SIH-26/hermes-agent/   Live agent runtime (model tools, gateway, curator, skills)
origo_runtime/        Signed audit, content guard, canaries, offline synthesis
origo-desktop/        Electron desktop shell
android/              Android companion (OrigoRemote)
docs/                 Handbook sources and ORCHESTRATION_MOAT.md runbook
tests/                Unit/integration tests (incl. test_phase1/2/4a/4c)
skills/  plugins/     Declarative skills and loopback-only plugin surface
scripts/              Setup, validation, and release helpers
EVIDENCE.md           Final measured evidence for Phases 1-4C
CHANGELOG_PHASES_1_4C.md  Phase-by-phase changelog
```

Download `Indra-Setup-1.8.0-rc.1.exe` from the [release](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v1.8.0-rc.1) (verify `SHA256SUMS.txt` first; the candidate installer is unsigned), install, then configure a provider under Keys/Models. Offline knowledge retrieval requires the [Microsoft Visual C++ v14 x64 runtime](https://aka.ms/vc14/vc_redist.x64.exe). From a source checkout, launch the desktop app with:

```powershell
.\start_origo_product.ps1
```

Run the 60 targeted harness tests from the repo root:

```powershell
python -m unittest tests.test_phase4c_rag_acl tests.test_phase4a tests.test_phase1_reliability tests.test_phase2_self_upgrade tests.test_harness tests.test_tools tests.test_evidence
```

Expected: `Ran 60 tests - OK (skipped=1)`.

## Open-Core Model

- **Free MIT Local Workstation (today):** the full local-first harness above under the MIT License. Local storage, local execution, approval-first writes, provider choice including offline Ollama/llama.cpp/vLLM.
- **Planned Corporate Harness:** org mesh sharing, RBAC tiers and execute-without-view at org scale, ERP/SQL MCP connectors, and local PII redaction for regulated deployments. These are planned, not shipped, and no paid seats exist yet.

## Honest Status and Attribution

- **Pre-adoption:** 0 paid seats. Validation on a second Windows PC is still pending.
- **Platform:** Windows x64 today. Services bind to loopback by default.
- **Data boundary:** hosted cloud APIs receive whatever context you send them unless you route locally. Local files, `state.db`, audit trails, and RAG indexes stay on disk; OneDrive-synced folders sync like any other files.
- **Attribution:** Indra is built on the Nous Research Hermes agent codebase (see [NOTICE.md](NOTICE.md)). Funding and grant profile: [FUNDING_PLAN.txt](FUNDING_PLAN.txt). Security policy: [SECURITY.md](SECURITY.md). Code of conduct and contributions: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE). Imported components retain their original licenses and attribution in [NOTICE.md](NOTICE.md).
