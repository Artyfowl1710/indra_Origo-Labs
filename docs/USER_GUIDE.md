# Indra Setu User Guide

This guide walks through every section of the **Indra Setu** desktop interface.

## Top Navigation

| Tab | Route | Purpose |
|---|---|---|
| **Chat** | `/chat` | Interactive workspace chat, tool execution, thinking depth, permission pill, and artifact preview |
| **Nexus & Proof** | `/nexus` | Live session telemetry, edited-file receipts, local-to-cloud scheduler, Proof Cards, 1-tap approvals, and Failure Museum |
| **Knowledge** | `/files` | Upload documents or code assets, toggle OCR, index RAG, and manage Org RBAC + peer access tiers |
| **Peers** | `/peers` | Connect multiple Indra workstations on LAN with invite codes and scoped RPC query/execute permissions |
| **Permissions** | `/permissions` | Configure `Ask`, `Allow for Me (Session)`, `Always Allow for Me`, `Turbo (Zero prompts)`, or `Block Web` |
| **Models** | `/models` | Switch between local GGUF / Ollama servers and OpenAI-compatible free or hosted providers |
| **Auto Routing** | `/auto-routing` | Configure routing rules across local and cloud endpoints |
| **Audit** | `/logs` | Inspect runtime logs and audit history |

Additional tools live under **More**: Runtime (`/system`), Sandbox (`/sandbox`), Sessions (`/sessions`), Skills (`/skills`), Automations (`/cron`), Extensions (`/plugins`), Tool connectors (`/mcp`), Integrations (`/channels`), Event hooks (`/webhooks`), Pairing (`/pairing`), Profiles (`/profiles`), Analytics (`/analytics`), Settings (`/config`), Keys (`/env`), and Documentation (`/guide`).

## 1. Chat Workspace

- **Mode selector**: Choose `Normal chat` (Personal library / local workspace), `Direct in folder` (granted project root), or `Isolated Git worktree` for repository edits.
- **`Allow ·` pill**: Quick-switch permission presets (`Ask`, `Session`, `Always`, `Turbo`, `Block web`) directly from the composer.
- **`Think ·` pill**: Adjust reasoning depth (`Off`, `Low`, `Med`, `High`). Defaults to `Low` (honoring `agent.reasoning_effort` in `config.yaml`) so small local models stay fast and reliable.
- **VS Code Review toggle**: When the VS Code bridge extension is connected, switch between `VSC · Review` (queue side-by-side diffs) and `VSC · Auto` (apply immediately).
- **Tool execution**: Local workspace chats include `terminal`, `read_file`, `write_file`, `patch`, `search_files`, `execute_code`, memory, and skills. Vision tools are hidden automatically for text-only models (`supports_vision: false`).

## 2. Nexus & Proof

- **KPI Cards**:
  - **Nexus Speed**: Displays live non-mock burst speed (`tok/s` + `TTFT`), failed burst count if errors occurred, or live chat cache-hit ratio when no Nexus burst has run yet. Mock/demo rows (`is_mock=1`) are always excluded.
  - **Savings vs Frontier**: Cumulative non-mock estimated spend vs frontier baseline.
  - **Safety & Museum**: Failure Museum preventions, RBAC blocks, and Skeptic catches.
  - **Harness Level**: Composite 0-100 score reflecting verification, prevention, RBAC, and speed.
- **Live Session & File Evidence**: Shows real API/tool counts and cache hit ratio from `state.db` alongside actual edited-file receipts from `verification_evidence.db`.
- **Local-to-Cloud Cron Scheduler**:
  - Set **Provider** to `Current Active Model (Local or Free Config)` and leave **Model override** blank so schedules automatically follow whichever local or free model you currently use.
  - Click **Save Schedule** to create or update a job, **Run Now** to execute against the real resolved target, or **Offline Demo** to run a deterministic mock check clearly labeled `DEMO`.
- **Shareable SHA-256 Proof Card**: Inspect or copy Markdown/JSON receipts anchored by file hashes, test results, and Skeptic verdict. Click any row in **Recent Nexus Runs** to load its receipt.
- **Living Failure Museum**: View auto-captured failure signatures, root causes, and guardrail rules injected before future runs.

## 3. Knowledge Studio & Org RBAC

- Upload PDFs, Markdown, text, or Python/script files.
- Enable **OCR** when ingesting scanned documents.
- Assign access tiers per path prefix for both the local agent and connected peers:
  - `read_allowed`: Content may be retrieved and read.
  - `execute_without_view`: Metadata/hash only; raw text is stripped before any cloud call.
  - `execute_only`: Script asset kept out of RAG prose index; exposed strictly for controlled execution.
  - `denied`: Excluded at the SQL layer before scoring or retrieval.

## 4. Connected Indras (Peers)

- Generate a local peer invite from **Peers**.
- Connect another Indra instance on your LAN to share approved knowledge queries or run `execute_only` tools subject to peer RBAC tiers.

## 5. Permissions & Turbo Mode

- Use **Ask** for strict confirmation on sensitive operations.
- Use **Allow for Me (Session)** or **Always** for routine workflows (note that `ContentGuard` still enforces one-shot review on tainted turns in these modes).
- Use **Turbo (Zero prompts)** when you want zero permission questions across all standard tool, `ContentGuard`, protected-file, plugin-approve, and lazy-deps TTY confirmation gates. Loop guardrails and Audit logging stay ON. Toggling off restores normal gates immediately.

## 6. Models & Keys

- Enter API keys under **Keys** (`/env`) or configure custom local/free endpoints under **Models** (`/models`) -> **Connect a model endpoint**.
- Never commit `.env` or `auth.json`.
