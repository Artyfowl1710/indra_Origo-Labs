<div align="center">

<h1>INDRA by Origo Labs</h1>

<h3>The Local-First AI Operating Harness That Heals Itself.</h3>

<p>
  <strong>Model-independent. Zero silent failures. Cryptographically proven.</strong><br/>
  Built on Nous Research Hermes. MIT Open-Source.
</p>

<p>
  <a href="https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v1.8.0-rc.1">
    <img src="https://img.shields.io/badge/Release-v1.8.0--rc.1-f59e0b?style=for-the-badge" alt="Release v1.8.0-rc.1" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/License-MIT-10b981?style=for-the-badge" alt="MIT License" />
  </a>
  <a href="EVIDENCE.md">
    <img src="https://img.shields.io/badge/Harness_Tests-60%2F60_Passing-22c55e?style=for-the-badge" alt="60/60 Tests Passing" />
  </a>
  <a href="EVIDENCE.md">
    <img src="https://img.shields.io/badge/Local_Dispatch-0.08s-3b82f6?style=for-the-badge" alt="0.08s Local Dispatch" />
  </a>
  <a href="EVIDENCE.md">
    <img src="https://img.shields.io/badge/Live_Spend-%241.23_%2F_1.90M_Tokens-8b5cf6?style=for-the-badge" alt="$1.23 per 1.90M Tokens" />
  </a>
  <a href="https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v1.8.0-rc.1">
    <img src="https://img.shields.io/badge/Platform-Windows_x64-0ea5e9?style=for-the-badge" alt="Windows x64" />
  </a>
</p>

<p>
  <a href="https://youtu.be/VaGPMDl_C1Q?si=ZFUnSe6nXm66lEL0"><strong>Watch 3-Min Demo</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v1.8.0-rc.1"><strong>Download v1.8.0-rc.1</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="EVIDENCE.md"><strong>Proof Ledger (EVIDENCE.md)</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="CHANGELOG_PHASES_1_4C.md"><strong>Changelog</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="docs/ORCHESTRATION_MOAT.md"><strong>Orchestration Runbook</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://Artyfowl1710.github.io/indra_Origo-Labs/"><strong>Handbook</strong></a>
</p>

</div>

---

> **Most AI agents are thin cloud wrappers.** They lock you into one vendor's pricing, silently burn tokens retrying broken JSON tool calls, lose context when you switch models, push raw company data to external servers, and tell you *"Done!"* without proving a single file changed.
>
> **Indra is a local-first AI operating harness.** It runs on your own machine, routes across cloud APIs and local Ollama models, catches malformed tool calls before execution, recovers mid-flight, benchmarks its own proposed upgrades before promoting anything, enforces local RBAC on company knowledge, and signs every run with SHA-256 cryptographic receipts.

---

## Table of Contents

1. [Why Indra vs. Cloud-Only Coding CLIs](#why-indra-vs-cloud-only-coding-clis)
2. [System Architecture](#system-architecture)
3. [The Harness That Heals Itself](#the-harness-that-heals-itself)
4. [Session Continuity & Any-Model Support](#session-continuity--any-model-support)
5. [Local Org RBAC & Execute-Without-View RAG](#local-org-rbac--execute-without-view-rag)
6. [Async Orchestration, Cron & Mobile Approvals](#async-orchestration-cron--mobile-approvals)
7. [Verified Telemetry & Real-World Proofs](#verified-telemetry--real-world-proofs)
8. [Quickstart & Reproducing the 60/60 Test Pass](#quickstart--reproducing-the-6060-test-pass)
9. [Repository Map](#repository-map)
10. [Open-Core Model & Roadmap](#open-core-model--roadmap)
11. [Honest Status, Boundaries & Attribution](#honest-status-boundaries--attribution)

---

## Why Indra vs. Cloud-Only Coding CLIs

| Capability | Cloud-Only Coding CLIs | Indra Operating Harness |
| :--- | :--- | :--- |
| **Model Independence** | Locked to 1 vendor, 1 rate limit, and 1 billing tier | **BYOM routing** across 10+ cloud APIs & local Ollama / llama.cpp / vLLM |
| **Tool Reliability** | Silent retry loops burn tokens on hollow/truncated JSON | **Pre-dispatch payload guards + per-session `CircuitBreaker` + chunked auto-recovery** |
| **Self-Optimization** | Static prompt loop; repeats the same failures forever | **Sandboxed `bench.py` regression gate** (`keep=False` blocks weak upgrades) |
| **Proof of Work** | Unverified text claims ("I updated the file") | **SHA-256 `EVIDENCE.md` + HTTP exit codes + local-vs-model latency split** |
| **Session Continuity** | Context breaks or forces a new chat on restart/model switch | **Provider-neutral `session_sanitize.py` + `state.db` restart hydration** |
| **Non-Thinking Models** | Breaks when reasoning fields are missing or unsupported | **Explicit `supports_reasoning` capability gate** (default `False`) |
| **Enterprise Data Boundary** | Sends raw repo/docs to vendor cloud by default | **Local RBAC + Execute-Without-View RAG + per-session `personal_temp/`** |
| **Async & Mobile Control** | Stuck inside an open desktop terminal tab | **Live Telegram/Slack ingress + cron jobs + parallel subagents** |

---

## System Architecture

Indra separates **local deterministic enforcement** (tool guards, policy gates, RBAC, audit hashing, SQLite telemetry) from **pluggable model inference** (cloud APIs or local Ollama). Both surfaces share one local state ledger (`state.db`).

```mermaid
flowchart TD
    subgraph Ingress["User & Async Ingress"]
        UI["Electron Desktop Shell<br/>(origo-desktop)"]
        TG["Telegram / Slack Adapters<br/>(hermes-gateway v0.21.0)"]
        CRON["Cron Scheduler &<br/>Parallel Subagents"]
    end

    subgraph Runtime["Local Deterministic Harness (Loopback Only)"]
        DISP["Tool Dispatcher & Pre-Dispatch Guards<br/>(tool_reliability.py + CircuitBreaker)"]
        SAN["Session Continuity & Sanitizer<br/>(session_sanitize.py + supports_reasoning gate)"]
        RAG["Local Org RBAC RAG Engine<br/>(app/rag.py + app/rag_acl.py)"]
        EV["Auto-Evidence & Signed Audit<br/>(auto_evidence.py + origo_runtime)"]
    end

    subgraph Storage["Local-First Persistence"]
        DB[("SQLite state.db<br/>43 sessions / 838 msgs / cost ledger")]
        IDX[("SQLite rag.sqlite3<br/>FTS5 + BM25 + RRF + ACLs")]
        SNAP["Timestamped Rollback Snapshots"]
    end

    subgraph Inference["Pluggable BYOM Inference"]
        CLOUD["Cloud APIs<br/>(OpenRouter / Frontier Models)"]
        LOCAL["Local Inference<br/>(Ollama / llama.cpp / vLLM)"]
    end

    UI --> DISP
    TG --> DISP
    CRON --> DISP
    DISP --> SAN
    SAN --> CLOUD
    SAN --> LOCAL
    DISP --> RAG
    DISP --> EV
    EV --> DB
    RAG --> IDX
    EV --> SNAP
```

---

## The Harness That Heals Itself

Free, cheap, and even frontier models routinely drop large file payloads, violate strict tool schemas, or get stuck in infinite retry loops. Indra treats model unreliability as a **systems engineering problem**, not a prompt engineering problem.

```mermaid
flowchart TD
    START["1. Incoming Tool Call"] --> GUARD["2. Pre-Dispatch Payload Guard<br/>(tool_reliability.py)"]
    GUARD -->|"Hollow / truncated payload"| REJECT["Reject with payload_dropped +<br/>exact schema-diff & chunking hint"]
    REJECT --> CB{"Same failure<br/>2x in session?"}
    CB -->|"Yes"| TRIP["CircuitBreaker Trips (circuit_open)<br/>Inject deterministic remediation"]
    CB -->|"No"| START
    GUARD -->|"Valid payload"| EXEC["3. Execute Locally (0.08s dispatch)"]
    TRIP --> EXEC
    EXEC --> PROOF["4. Auto-Evidence Engine<br/>SHA-256 hashes + exit codes + latency split"]
    PROOF --> MINE["5. state.db Friction Miner<br/>Detect recurring tool & routing bottlenecks"]
    MINE --> BENCH["6. Sandboxed bench.py Regression Gate<br/>(Required: gain >= +10%, regression <= 5%)"]
    BENCH -->|"keep=False"| BLOCK["Auto-Rejected (Propose-Only)<br/>4 weak local models blocked in live test"]
    BENCH -->|"keep=True"| HITL["7. Human Approval Gate +<br/>Pre-Edit Snapshot Rollback"]
```

### Real Self-Healing Proofs (Not Theoretical)

- **Chunked Auto-Recovery on a `$0` Model:** When running on `meta/muse-ember-1.1:free` (`$0`), the model dropped `3` consecutive `write_file` payloads. Indra's payload guard returned exact schema diagnostics and chunking hints, guiding the agent to recover cleanly via `4` verified chunked appends (`4,536 -> 8,857 -> 11,493 -> 15,689 bytes`), verify `HTTP 200` on loopback, and distill a reusable skill (`3d-portfolio-build`, `447 bytes`).
- **Circuit Breaker Protection:** In live telemetry, `2` `payload_dropped` rejections and `1` `circuit_open` trip stopped runaway retry loops before they could exhaust context or rate limits (`13/13` tests passing in `tests/test_phase1_reliability.py`).
- **Honest Regression Lock (`keep=False`):** When Indra's `self_upgrade` loop proposed routing read-only subtasks to local models (proposal `b721f1028159`), `bench.py` benchmarked `4` local candidates (`origo-qwen35` 4B at `3.6s - 8.8s`, `0/3` pass; `origo-gemma2` 2B at `33.6s`, `1/3` pass; plus `2` non-thinking local models). Every single candidate failed the accuracy bar, so `bench.py` automatically returned `keep=False` and refused to promote the downgrade (`10/10` tests passing in `tests/test_phase2_self_upgrade.py`).

---

## Session Continuity & Any-Model Support

Real agent work spans hours, restarts, and rate-limit switches. Phase 4A eliminates vendor lock-in mid-conversation:

- **Cross-Model History Sanitization (`session_sanitize.py`):** Strips foreign `reasoning`, `reasoning_content`, `reasoning_details`, and `<think>` blocks at three boundaries (wire-send chokepoint, transport build, and `switch_model()`), so switching from **Thinking Model A -> Thinking Model B** or **Thinking -> Non-Thinking** never crashes with provider-specific HTTP 400 errors.
- **Orphan Tool-Call Closure:** If a crash or restart interrupts a tool call mid-turn, `close_or_drop_orphan_tool_calls()` closes dangling calls cleanly instead of poisoning the conversation history.
- **Same-Session Restart Hydration:** `app/main.py` (`_hydrate_history()`) automatically reloads prior turns from `state.db` when a restarted client reconnects to an existing `conversation_id`.
- **Non-Thinking Model Support:** Outbound `reasoning` / `thinking` request parameters are strictly gated behind an explicit `supports_reasoning` capability flag (default `False`), allowing fast non-thinking cloud and local Ollama models to execute chat and tool calls cleanly without synthesizing fake reasoning blocks.
- **Trusted Workspace Reads:** `agent/file_safety.py` whitelists resolved workspace source trees (`app/`, the integrated agent/workbench, `tests/`, `docs/`) strictly **after** credential denials (`.env*`, `auth.json`, token files remain unconditionally blocked).

*Verified by `11/11` dedicated unit tests in `tests/test_phase4a.py`.*

---

## Local Org RBAC & Execute-Without-View RAG

Companies want agents that can answer questions and run workflows over internal codebases and docs without duplicating files or exposing sensitive secrets to every user or model context.

```mermaid
flowchart TD
    REQ["RAG Query + session_id"] --> SAN["Sanitize session_id<br/>(Regex: rejects .., /, \\)"]
    SAN --> ACL["app/rag_acl.py<br/>Longest-Prefix RBAC Resolver"]

    ACL -->|"denied"| DENY["Excluded at SQL Level<br/>(NOT IN before FTS5 ranking)"]
    ACL -->|"execute_without_view"| EWV["Column-Projected Response<br/>Returns acl_tier + text_sha256_16 + scores ONLY<br/>(raw c.text never selected into context)"]
    ACL -->|"read_allowed"| ALLOW["Full Chunk Text + Citations<br/>(FTS5 BM25 + RRF Fusion)"]
    ACL -->|"personal_temp/<session_id>/"| TEMP["Owner Session Only<br/>(Strict Session A / Session B Isolation)"]
```

### Live RBAC Management API

Configure and inspect path-prefix access tiers at runtime without editing SQLite manually:

```bash
# List active RBAC rules
curl [http://127.0.0.1:8000/api/rag/acl](http://127.0.0.1:8000/api/rag/acl)

# Restrict a sensitive directory to Execute-Without-View (zero raw secret leakage)
curl -X POST [http://127.0.0.1:8000/api/rag/acl](http://127.0.0.1:8000/api/rag/acl) \
  -H "Content-Type: application/json" \
  -d '{"path_prefix": "docs/payroll/", "tier": "execute_without_view"}'

# Block a directory completely at the SQL layer
curl -X POST [http://127.0.0.1:8000/api/rag/acl](http://127.0.0.1:8000/api/rag/acl) \
  -H "Content-Type: application/json" \
  -d '{"path_prefix": "secrets/", "tier": "denied"}'
```

- **Fail-Closed by Default:** Once any ACL rule is configured, unlisted paths automatically default to `execute_without_view` (and when no ACL rules exist, legacy `read_allowed` keeps single-user setups backward-compatible).
- **Private Scratch Documents:** Drop personal temporary documents into `personal_temp/<session_id>/` for instant RAG retrieval that is strictly invisible to every other session.

*Verified by `8/8` dedicated tests in `tests/test_phase4c_rag_acl.py` (including zero raw-secret serialization checks, Session A/B isolation, and path-traversal rejection).*

---

## Async Orchestration, Cron & Mobile Approvals

Unlike terminal-bound coding CLIs, Indra runs as an always-on local operating layer:

- **Live Messaging Ingress:** `hermes-gateway v0.21.0` connects directly to **Telegram** (verified live: `connected`, `error_code: None`, pinned on `python-telegram-bot[webhooks]==22.8`) and **Slack** (`slack-bolt==1.30.0`, `slack-sdk==3.43.0`).
- **Parallel Subagent Fan-Out & Outbound Policy Gates:** In live Phase 3 smoke testing (`deleg_a398ef13`), Subtask A audited `48` workspace doc links in `97.9s` (`8` API calls, `$0.00`, hashed output `c44ecff5bd67975b`), while policy-blocked Subtasks B and C were halted deterministically in `0.73s` and `0.70s` at `$0.00` before a single external model request left the machine.
- **Runbook:** Full orchestration, fan-out budgets, and delivery receipts are documented in [docs/ORCHESTRATION_MOAT.md](docs/ORCHESTRATION_MOAT.md).

---

## Verified Telemetry & Real-World Proofs

Every figure below comes directly from local `state.db` queries, timed probes, and automated `unittest` runs on the development machine. Full hashes and receipts live in [EVIDENCE.md](EVIDENCE.md).

| Metric | Measured Value | How Verified |
| :--- | :--- | :--- |
| **Local Tool Dispatch** | `0.08s - 0.09s` (`~4ms` local HTTP) | Timed local dispatch & loopback HTTP probe |
| **Cloud API Round-Trip** | `0.54s` to OpenRouter (`0.048s` DNS, `0.124s` connect) | Timed HTTPS probe (`HTTP 200`) |
| **Live Logged Usage** | `$1.23` total across `1.90M` tokens (`1,686,255` in / `217,354` out) | Read-only SQL rollup of `state.db` (`43` sessions, `838` msgs, `10` models) |
| **Top Executed Tools** | `terminal` (136), `execute_code` (69), `vision_analyze` (50), `read_file` (30), `write_file` (24) | Live tool-call counts in `state.db` |
| **Automated Harness Suite** | **`60/60` targeted tests passing in `4.611s`** (`1` skipped) | Reproducible via `python -m unittest` below |
| **Regression Gate (`bench.py`)** | `4` weak local models auto-rejected (`keep=False`, stayed `propose-only`) | Live benchmark run (`gain >= +10%`, `regression <= 5%`) |
| **Live `$0`-Model Recovery** | Recovered from `3` dropped writes via `4` chunked appends (`15,689` bytes) | Disk SHA-256 verification + `HTTP 200` probe |
| **Workspace Hygiene Audit** | `588.9 MB` reclaimed from `208,878` scanned files (`dist/` untouched) | Verified `HTTP 200` + full test pass post-cleanup |

<details>
<summary><strong>Click to view the exact 60-test breakdown across Phases 1 to 4C</strong></summary>

- `tests/test_phase1_reliability.py` (`13` tests): CircuitBreaker trip/reset, hollow payload rejection, schema-diff diagnostics, idempotent docs seeding, SHA-256 `EVIDENCE.md` hash match.
- `tests/test_phase2_self_upgrade.py` (`10` tests): friction mining from `state.db`, propose-only mode, `bench.py` regression rejection (`keep=False`), HITL gate & snapshot rollback.
- `tests/test_phase4a.py` (`11` tests): thinking-to-non-thinking strip, thinking-to-thinking switch strip, same-model preservation, orphan tool-call close/drop, input immutability, trusted workspace allow vs `.env`/`auth.json` deny, `state.db` restart hydration, `supports_reasoning` overrides, non-thinking chat + tool-call completion.
- `tests/test_phase4c_rag_acl.py` (`8` tests): SQL-level `denied` exclusion, zero raw-secret leak on `execute_without_view`, `read_allowed` text return, Session A/B `personal_temp` isolation, path-traversal rejection, `/api/rag/acl` round-trip, idempotent shared-root ingest, legacy no-rules compatibility.
- Core suites (`18` tests): `test_harness.py`, `test_tools.py`, `test_evidence.py`.

</details>

---

## Desktop Chat, Review Mode & VS Code Companion

Key updates in the current branch (`fix/dashboard-mastheads-and-chat-layout`):

- **Two-Way VS Code Bridge ([`integrations/vscode-indra/`](integrations/vscode-indra/README.md)):** Loopback-only REST/WebSocket bridge (`/api/vscode/*`, runtime discovery via `vscode-runtime.json`) with generic Windows CLI detection, automatic project-session segregation (`workspace_root` / `library_only`), live editor context injection (stripped from displayed user bubbles), and instant Gateway event fanout across desktop and VS Code.
- **Non-Blocking Review vs Auto-Accept:**
  - **Review mode (default):** File edits (`write_file`, `patch`, `vscode_propose_diff`) never block the agent. Changes appear in a single compact collapsible **`N files changed`** tray above the composer (click to expand files, click a file for inline `+`/`-` diff, or open side-by-side in VS Code) with per-file `Accept` / `Revert` and bulk `Accept All` / `Revert All`.
  - **Auto mode:** Edits apply immediately without queueing or showing review panels.
  - Toggle synced between Indra Desktop and VS Code via `POST /api/vscode/review-policy`.
- **Unified Composer & Sidebar:**
  - Single rounded composer shell with delayed hover tooltips, `Direct in folder` / `Isolated Git worktree` mode, `Allow` preset, session-scoped **`Think · Off / Low / Med / High`** (`config.get` / `config.set` `reasoning`), conditional **`VSC · Review / Auto`** toggle, and combined Voice dictation + Live Voice Mode pill.
  - Rearranged chat sidebar with a **searchable project switcher dropdown** (scales to many projects without pushing down chats), compact **Project goal** bar, full-height scrollable **Sessions**, and a collapsible **Artifacts** drawer.
- **Persistent Worked Timer & Thinking History:** Turn durations are persisted in SQLite `display_metadata.duration_s` (`Worked Xmin Ysec` with live elapsed counter and timestamp fallback for legacy chats). Resumed chats reconstruct full intermediate `reasoning` / `reasoning_content` / `reasoning_details` and tool steps inside `"How INDRA worked"`.
- **UI/UX & Theme Fixes:** Fixed `<select>` / `<option>` contrast and `color-scheme` across all light and dark themes, unified modal/button/badge colors across Settings/Skills/Plugins/Nexus/Peers/Models/Permissions/Env/Sandbox, and removed the ambient city background graphic.
- **Browser Automation:** Added local Playwright browser driver support (`tools/playwright_browser_driver.py`, `tools/playwright_browser_daemon.mjs`).

Verify the VS Code bridge and workspace suites:
```powershell
$env:PYTHONPATH = "indra\SIH-26\hermes-agent;."
python -m unittest discover -s tests -p "test_vscode_bridge.py" -v
python -m unittest discover -s tests -p "test_workspace_product.py" -v
```

---

## Quickstart & Reproducing the 60/60 Test Pass

### 1. Windows x64 Installer (Fastest)
1. Download `Indra-Setup-1.8.0-rc.1.exe` from [GitHub Releases](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v1.8.0-rc.1) and verify `SHA256SUMS.txt` *(the candidate installer is currently unsigned)*.
2. Install the [Microsoft Visual C++ v14 x64 Runtime](https://aka.ms/vc14/vc_redist.x64.exe) if using offline local RAG retrieval.
3. Launch Indra Desktop and configure any cloud API key or local Ollama / llama.cpp / vLLM server under **Keys / Models**.

### 2. Run From Source
```powershell
git clone
