# Indra by Origo Labs - Complete User Manual

**Product:** Indra (`Origo Labs - Sovereign Intelligence Workbench`)
**Source Package Version:** `1.7.2` (Release packager target: `1.8.0-rc.1`)
**Platform:** Windows x64 Desktop (Electron + React workbench + Python/Hermes core runtime)

This manual explains **why** each Indra feature exists, **what** it does, **where** to find every screen, button, and setting in the live application, and **how** teammates and coworkers can collaborate safely with role-based permissions.

---

## Table of Contents

1. [What Indra Is and Why It Exists](#1-what-indra-is-and-why-it-exists)
2. [Installation, Launchers, and Data Layout](#2-installation-launchers-and-data-layout)
3. [Navigation Map (Every Desktop Screen)](#3-navigation-map-every-desktop-screen)
4. [Chat (Command Center), Projects, Goals, and Voice](#4-chat-command-center-projects-goals-and-voice)
5. [Models, Keys, Auto Routing, and Safe Model Switching](#5-models-keys-auto-routing-and-safe-model-switching)
6. [Permissions, Allow for Me, Sandbox, and Security Shields](#6-permissions-allow-for-me-sandbox-and-security-shields)
7. [Knowledge Studio, SOTA Hybrid RAG, OCR, and Dual Org RBAC](#7-knowledge-studio-sota-hybrid-rag-ocr-and-dual-org-rbac)
8. [Connected Indras (Team Peer Collaboration)](#8-connected-indras-team-peer-collaboration)
9. [Nexus and Proof, Scheduler, Skeptic Verifier, Failure Museum, and Telegram](#9-nexus-and-proof-scheduler-skeptic-verifier-failure-museum-and-telegram)
10. [Integrations, Automations, Skills, MCP, Runtime, Phone Access, and CLI](#10-integrations-automations-skills-mcp-runtime-phone-access-and-cli)
11. [Verified Benchmarks and Reproduction Commands](#11-verified-benchmarks-and-reproduction-commands)
12. [Troubleshooting and Known Boundaries](#12-troubleshooting-and-known-boundaries)

---

## 1. What Indra Is and Why It Exists

### Why Standard Chatbots and Unprotected Coding Agents Fall Short
- **Silent fake-success:** Standard coding loops let an agent declare "all done" even when a test failed, a file edit was truncated, or an output file was never verified on disk.
- **Repeated mistake loops:** Plain agents hit the same shell or schema error five times in a row, burning tokens and timing out.
- **Model-switch context corruption:** Switching between a thinking/reasoning model and a non-reasoning model (or switching providers mid-chat) often breaks requests with HTTP 400 errors or orphaned tool calls.
- **All-or-nothing file exposure:** Dumping your folder into plain RAG exposes private notes or credentials to every prompt and polls Python scripts as noisy prose chunks.
- **Zero team collaboration firewall:** Single-user desktop agents cannot let a coworker query your project docs or run an approved utility script without emailing raw secret source files.

### How Indra Solves This (Architecture Overview)
1. **Local-First Electron Desktop App (`Indra.exe`):** Runs on your Windows machine using a bundled Python runtime and local SQLite + FTS5 storage (`data/` or `%LOCALAPPDATA%\OrigoLabs\Indra`).
2. **Scoped Projects & Verified Project Goals:** Bind a chat to a specific local folder and attach machine-checked test commands and turn limits before work finishes.
3. **SOTA Hybrid RAG + Dual Org RBAC:** Separates readable docs from `execute_only` scripts (using Python AST parsing), compresses dense vectors 32x with 1-bit Binary Quantization, adds optional local OCR, and enforces separate SQL-level permissions for your own **Agent** vs your **Org Peers**.
4. **Connected Indras:** Pair teammates' Indra workstations over LAN or private HTTPS using revocable `indra-invite://` bundles so coworkers can search shared knowledge and execute permitted Python entrypoints remotely under fail-closed RBAC.
5. **Phase 1 Reliability + Phase 4A Hygiene + Phase 5 Verification:** Validates hollow payloads before execution, trips a per-session `CircuitBreaker` on repeated identical errors, strips foreign reasoning blocks when switching models, injects <= 300-token **Failure Museum** guardrails, verifies outputs through a separate **Independent Skeptic Verifier**, and signs a **SHA-256 Proof Card**.

---

## 2. Installation, Launchers, and Data Layout

### Option A: Packaged Windows Release (`Indra-Setup-1.8.0-rc.1.exe` or Portable ZIP)
When using a built Windows release package (`scripts/build_public_release.py`):
- **Installer (`Indra-Setup-<version>.exe`):** Installs into `%LOCALAPPDATA%\Programs\OrigoLabs\Indra` without requiring admin privileges and creates a Start Menu shortcut under `Origo Labs\Indra`. Always compare the `SHA256SUMS.txt` hash before running an unsigned candidate build.
- **Portable Archive (`Indra-<version>-windows-x64-portable.zip`):** Extract and run `Indra.exe` directly.
- **Release Runtime State Location:** User data, SQLite databases, and logs live outside the install folder under `%LOCALAPPDATA%\OrigoLabs\Indra` (`Indra-CLI.cmd` uses `HERMES_HOME=%LOCALAPPDATA%\OrigoLabs\Indra\profile`).
- **Offline Bundled Documentation:** Included under `resources/app/docs/` inside the installed or portable directory, including this `USER_MANUAL.md`.

### Option B: Source Checkout Launchers (Inside `indra_origo_v1_7_2/`)
If your team runs directly from the repository folder:

| Launcher File | Purpose | Profile / User Data Directory |
| --- | --- | --- |
| `start_origo.bat` | **Recommended entry point.** Invokes `start_origo_auto.ps1`. | `data\indra-auto-home` + `data\origo-auto-desktop` |
| `start_origo_auto.ps1` | Checks local Ollama `llama-server.exe` + GGUF models (`Qwen3.5-4B-Q4_K_M.gguf`, `Qwen2-VL-OCR-2B-Instruct.Q4_K_M.gguf`, `mmproj-Qwen2-VL-2B-Instruct-f16.gguf`). If offline/missing, still boots Electron and opens a notice pointing to `/models`. | `data\indra-auto-home` |
| `start_origo_cpp.ps1` | Starts verified local `llama-server.exe` with `-Model qwen \| gemma \| vision`, allocates a loopback port, writes `data\cpp-runtime.json`, configures the profile, and launches Electron. Supports `-ServerOnly`. | `data\indra-cpp-home` + `data\origo-cpp-desktop` |
| `start_origo_local.ps1` | Connects to local Ollama daemon (`http://127.0.0.1:11434/v1`, model `origo-qwen35:latest`) and starts Electron. | `data\indra-local-home` + `data\origo-local-desktop` |
| `start_origo_indra.ps1` | Direct `apps/desktop` developer Electron launcher using `.indra-python`. | `data\indra-home` + `data\indra-desktop` |
| `start_origo_product.ps1` | Shared desktop process launcher called by the auto/cpp/local PowerShell wrappers. | Inherited `ORIGO_HOME` |

> **Important for Teams:** Never copy or commit `.env`, `.env.*`, `data/`, `logs/`, `artifacts/`, `workspace/`, `*.sqlite3`, or API tokens into Git or release ZIPs.

---

## 3. Navigation Map (Every Desktop Screen)

Indra uses a clean top bar so security, knowledge, collaboration, and execution controls never crowd a single page (`web/src/App.tsx`).

### Primary Top Navigation Bar
| Tab Label | Route | What It Is For |
| --- | --- | --- |
| **INDRA / ORIGO LABS** (Logo) | `/overview` | Overview dashboard (`HomePage`): recent sessions, quick links, and runtime health. |
| **Chat** | `/chat` | Command Center (`ConversationPage`): persistent AI workspace with Projects, Goals, Voice, Attachments, Allow selector, and in-place Model Switcher. |
| **Nexus & Proof** | `/nexus` | Cloud-burst speed/savings KPIs, benchmarks, Local-to-Cloud Cron Scheduler, SHA-256 Proof Cards, 1-Tap Approvals, and Living Failure Museum. |
| **Knowledge** | `/files` | Workspace file browser + Knowledge Studio: multi-file/folder ingestion, OCR, code-exec mode, SOTA hybrid search, Dual Org RBAC matrix, and freshness review. |
| **Peers** | `/peers` | Connected Indras: node identity, `indra-invite://` bundles, cross-Indra RBAC knowledge queries, and remote `execute_only` tool execution. |
| **Permissions** | `/permissions` | Workstation **Allow for Me** presets (`ask`, `allow_for_me_session`, `allow_for_me_always`, `deny`), safe workspace writes toggle, and saved tool grant revocation. |
| **Models** | `/models` | Primary model selector, model usage analytics, `Auxiliary Tasks` specialists (Vision, Compression, Review, etc.), and MoA configuration. |
| **Auto Routing** | `/auto-routing` | Live view of the active primary model, effective context window, specialist assignments, and media routing policy. |
| **Sandbox** | `/sandbox` | 1-click switcher between `Local Host (Native)` execution and `Docker Sandbox Container` isolation. |
| **Audit** | `/logs` | Tamper-evident SHA-256 / Ed25519 event audit log (`Activity`). |
| **Runtime** | `/system` | System hardware CPU/RAM/Gateway health, Doctor diagnostics, Security Audit, Backups/Restore, Rollback Checkpoints, Shell Hooks, and Memory Reset. |

### `More` Dropdown & Top-Right Cluster
Click **More** in the top navigation bar to access:
- **Sessions (`/sessions`):** Search, resume, rename, export, import, or prune conversation histories across profiles and channels.
- **Skills (`/skills`):** Browse, inspect, scan, toggle, or create reusable markdown agent skills.
- **Automations (`/cron`):** Visual cron schedule builder, automation blueprints, pause/resume/trigger controls, and delivery targets.
- **Extensions (`/plugins`):** Installed plugin management and custom plugin tabs.
- **Tool connectors (`/mcp`):** MCP server catalog, custom MCP servers, connectivity tests, and OAuth flows.
- **Integrations (`/channels`):** Setup wizard for Telegram, WhatsApp (`whatsapp-bridge`), Slack, and messaging gateway status.
- **Event hooks (`/webhooks`):** Inbound webhook routes that trigger agent actions or cron tasks.
- **Pairing (`/pairing`):** Approve or revoke paired remote messaging callers.
- **Profiles (`/profiles`):** Isolated workspaces with independent models, `SOUL.md`, keys, and descriptions.
- **Analytics (`/analytics`):** Token usage, cache read/write breakdown, cost reporting, and coverage notices.
- **Settings (`/config`):** Full categorized `config.yaml` editor and raw YAML toggle (also accessible from the top-right gear icon).
- **Keys (`/env`):** Manage provider API keys, messaging tokens, and custom OpenAI-compatible endpoints.
- **Documentation (`/guide`):** Built-in quick reference docs view.

In the top-right corner, you also have the **Theme Switcher** (Light / Dark / Ember / Teal themes), **Language Picker**, **Sessions Search shortcut**, live **Runtime Ready / Runtime stopped** pill, and **Settings** gear icon.

---

## 4. Chat (Command Center), Projects, Goals, and Voice

### Why It Exists
Ordinary chat interfaces lose context across tabs, lack folder scoping, and have no way to verify whether a multi-step coding or research request actually succeeded. Command Center keeps your session alive across tab switches (`display:none` host persistence) while scoping file reads and quality gates to one chosen project.

### Step-by-Step Usage (`Chat` -> `/chat`)
1. **Select or Grant a Project Folder (Left Sidebar -> `Projects`):**
   - By default, chat uses `Personal library`.
   - Click `+` (`Grant project folder access`) -> click `Choose folder...` (or paste a path) -> click `Grant & index documents`.
   - Clicking a project switches working directory and starts a clean chat scoped to that folder. Files auto-refresh incrementally every 60s (use the refresh icon to index on demand; `.env`, `.ssh`, `node_modules`, and secret files are excluded).
2. **Use Chat Header Controls (Top of Chat Area):**
   - **Connection & Context Pill** (green/red dot + `16K` badge): Opens `ServerSettingsModal` with tabs for **Server** (local/hosted URL + test connection), **Context** presets (`Eco` 4K, `Balanced` 16K, `Power` 32K, `Ultra` 64K), **RAG Vault**, **Artifactory**, and **Conversation** (records/export + `/goal` help).
   - **Artifacts:** Opens the artifact previewer modal (supports `.pptx`, `.docx`, `.pdf`, markdown, HTML, images). You can also click artifacts generated inside assistant messages or in the left-sidebar `Artifacts` card.
   - **New chat:** Clears the current view for a fresh session.
3. **Define a Verified Project Goal (`Project goal` panel or `/goal`):**
   - Click `Set project goal` in the left sidebar.
   - Fill out:
     - `What should Indra finish?` (objective)
     - `Completion evidence` (`verify:`)
     - `Scope / allowed project` (`boundaries:`)
     - `Preserve / constraints` (`constraints:`)
     - `Stop and ask when` (`stop_when:`)
     - `Maximum agent turns` (`1` to `200`, default `20`)
     - `Quality checks`: Add up to `12` shell test/lint commands (each with timeout `1` to `300` seconds and `0` to `5` retries). Quality checks execute in your configured execution backend (`Local Host` or `Docker Sandbox`) after agent turns; if a check exits non-zero, Indra will not mark the goal finished.
   - Saving creates a **paused** goal so you can review checks first. Click `Start goal` to run, `Pause` to interrupt, or `Edit goal` to revise.
   - Chat slash commands: `/goal status`, `/goal show`, `/goal pause`, `/goal resume`, `/title <Your chat name>`.
4. **Composer Controls (Bottom of Chat):**
   - `Attach` (`Paperclip`): Attach up to `32` files per message. Images route through your vision setup when configured.
   - `Voice Mode LIVE` (`Conversation Mode`): Opens full-duplex voice dialog connected to your configured voice/live audio model or local voice bridge, keeping API keys strictly on the backend and scanning outbound payloads with Vault Canaries.
   - `Dictate`: Records speech from your microphone and transcribes it directly into the chat input box when stopped.
   - `Allow` dropdown: Fast switcher for the four `Allow for Me` modes (`Ask each time`, `Session allow`, `Always allow`, `Block web`).
   - **Model Selector (bottom-right pill):** Click to open `ModelPickerDialog` and switch provider/model **in place** without losing your current chat transcript or reloading the window.
   - Keyboard shortcuts: `Enter` sends; `Shift+Enter` inserts a new line.
5. **Handling Interactive Approvals and Clarifications:**
   - When the agent needs permission to run a sensitive tool or shell command, an amber `Action Requires Approval` card appears showing the exact command/tool. Choose `Approve (Once)`, `Allow for me (session)`, `Always allow for me`, or `Deny / Reject`.
   - When the agent asks structured questions (`clarify`), a blue `Clarification Needed` card appears with one-tap choices or a custom reply box.
6. **Personal Memory Onboarding (`PersonalMemory`):**
   - On first use (and editable later), you can enter preferred name, interests, working style instructions, and up to `20` reviewed facts.
   - **Opt-in privacy:** `Include this personal context in future model requests` is **off by default**. Checking `Sync personal details with other opted-in profiles on this PC` shares only local preferences (never cloud keys or file access). You can import exported memories (`.txt`, `.md`, `.json`, max `128 KiB`), review quarantined candidates, and commit within a 15-minute review window.

---

## 5. Models, Keys, Auto Routing, and Safe Model Switching

### Why It Exists
Depending on a single cloud vendor causes rate-limit stalls, lock-in, and high bills. Conversely, switching providers mid-session breaks most frameworks because reasoning signatures (`reasoning_content`, `<think>` tags, `reasoning_details`) from model A cause HTTP 400 errors on model B.

### Setting Up Providers and API Keys (`More` -> `Keys` / `/env`)
1. Open **Keys** (`/env`) or set variables in your profile `.env` file (`config_env.py` never returns raw secret values without explicit reveal/test actions).
2. Common providers supported out of the box:
   - **OpenRouter:** `OPENROUTER_API_KEY` (optional `OPENROUTER_BASE_URL`, `OPENROUTER_MODEL`)
   - **Fireworks Nexus:** `FIREWORKS_API_KEY`, optional `FIREWORKS_BASE_URL`, `FIREWORKS_NEXUS_MODEL`, `FIREWORKS_NEXUS_MODE` (`open_weight` or `open_and_closed`), `FIREWORKS_NEXUS_OPEN_MODEL`, `FIREWORKS_NEXUS_HYBRID_MODEL`
   - **Requesty Router:** `REQUESTY_API_KEY`, `REQUESTY_BASE_URL`, `REQUESTY_MODEL`
   - **FreeAI / Custom OpenAI-Compatible Endpoints:** Add via **Keys -> Custom Endpoints** (or set `OPENAI_BASE_URL` + `OPENAI_API_KEY`). You can test/validate endpoints directly before activating them.
   - **Local Inference (Ollama / llama.cpp):** Started automatically via `start_origo_auto.ps1`, `start_origo_cpp.ps1`, or `start_origo_local.ps1` using loopback URLs (`http://127.0.0.1:...`).

### Selecting Models and Specialists (`Models` -> `/models` & `Auto Routing` -> `/auto-routing`)
- **Models (`/models`):** Set the primary chat model, inspect 7d/30d/90d token + cost metrics, and click **Auxiliary Tasks** to assign faster/cheaper models to 11 specialized background tasks:
  `Vision`, `Compression`, `Skills Hub`, `Approval`, `MCP`, `Title Gen`, `Review`, `Triage Specifier`, `Kanban Decomposer`, `Profile Describer`, and `Curator`. Leaving any task on `auto` inherits your main model.
- **Auto Routing (`/auto-routing`):** Displays the active primary model, detected context length, specialist table, and current media routing policy (so image/vision tasks use an explicit vision model or compatible primary).

### Zero-Crash Mid-Chat Hot Swapping (Phase 4A)
Whenever you switch models from `Chat` (`ModelPickerDialog`), `Models`, or `Nexus`:
- Indra applies the switch **in-place** (`config.set` + `indra:model-switched`) without destroying your chat history.
- `agent/session_sanitize.py` (`prepare_history_for_model` + `supports_reasoning` default-False gate) strips foreign reasoning keys/tags (`<think>`, `<thinking>`, `<thought>`, `<reasoning>`, `reasoning_content`, `reasoning_details`) and closes any interrupted dangling `tool_calls` with a neutral `"effect UNKNOWN - inspect current state"` notice (never fabricating synthetic success).

---

## 6. Permissions, Allow for Me, Sandbox, and Security Shields

### Why It Exists
Giving an AI agent unrestricted host execution after reading external files creates prompt-injection and data-exfiltration risk. Stopping for every trivial command destroys flow. Indra gives users explicit autonomy modes while keeping non-negotiable security invariants intact.

### 1. Permissions & Allow for Me (`/permissions` or `Allow` menu in Chat)
In **Permissions** (`/permissions` -> `Allow for Me & Tool Trust`), you can select one of four modes (`nexus_policy.json` synced live to active sessions via `_sync_approval_runtime`):

| Mode ID | UI Label | Behavior | Persists Across Restart? |
| --- | --- | --- | --- |
| `ask` | **Ask every time (default)** / **Ask each time** | Prompts you for confirmation on write/shell/network operations. | Yes |
| `allow_for_me_session` | **Allow for me - This session** / **Allow for Me (Session)** | Auto-approves normal session tool calls for your active chats without repeatedly nagging. | No (resets per runtime session unless switched back) |
| `allow_for_me_always` | **Allow for me - Saved across restarts** / **Always Allow for Me** | Saves smart auto-approval into `config.yaml` and permanent tool allowlists across restarts. | Yes |
| `deny` | **Block agent web access** / **Block Web** | Sets `network_policy` to `"deny"` and reverts auto-approvals to manual. | Yes |

Additional controls on **Permissions**:
- **Allow safe workspace writes for me:** Opt-in toggle gating file writes via SHA-256 content checks and verified backups (`.env` files remain blocked).
- **Saved Tool Pattern Grants:** Shows individual tools granted during chat (`(session)` or `(persistent)`) with 1-click **Revoke**, plus **Reset all saved grants**.

### 2. Execution Sandbox (`/sandbox`)
Open **Sandbox** (`/sandbox` -> `Work within your perimeter`) to switch between:
- **Local Host (Native):** Executes directly with your Windows Python environment inside the active project workspace (`./outputs/` etc.). Fast and has access to local document tools (`pypdf`, `python-pptx`, `reportlab`, etc.).
- **Docker Sandbox Container:** Runs commands as an argv list inside a disposable, isolated Docker container (requires Docker Desktop running; network is disabled by default; host folders require explicit mounts; no host-shell fallback).

### 3. Security Shields That Never Turn Off (Even in Allow-for-Me Modes)
- **Content Trust Guard (`origo_runtime/content_guard.py`):**
  Once a conversation turn ingests untrusted content (tool outputs, retrieved documents `<document_evidence>`, images `<image_evidence>`, web pages `<untrusted_content>`), that turn is marked exposed in `content-guard.sqlite3`.
  - Any subsequent risky/side-effecting tool triggers a forced **one-operation human approval** (`require_human_once`) with redacted argument details.
  - Critical execution/mutation tools (`skill_manage`, `write_file`, `patch`, `execute_code`, `terminal`) are **exempt** from Allow-for-Me auto-bypass when the turn has untrusted exposure (`_GRANT_EXEMPT_TOOLS`).
- **Offline Document Quarantine Scanner (`origo_runtime/content_safety.py`):**
  Scans documents up to `2,000,000` chars across 5 rule families (`instruction_override`, `role_spoofing`, `evidence_escape`, `secret_exfiltration`, `approval_bypass`) after Unicode NFKC normalization and control-character stripping. Flagged files are stored in `rag_quarantine` and excluded from all retrieval and embeddings.
- **Vault Canaries (`origo_runtime/canaries.py`):**
  Generates unique high-entropy tripwire tokens (`INDRA_CANARY_...`) and stores only their SHA-256 hashes locally (`security/canaries.sqlite3`). Before covered outbound requests or tool arguments leave the app, payloads are scanned across plain text, NFKC-normalized text, URL-decoded (`unquote`), `\uXXXX`-unescaped, and URL-safe Base64 forms (up to 32M scan chars). Any match blocks transmission and writes a signed `security.canary_blocked` event to **Audit**.
- **Tamper-Evident Audit Log (`Audit` -> `/logs`, `origo_runtime/audit.py`):**
  Every security decision, ACL update, peer invocation, upload, and quarantine event is written to `provenance/events.sqlite3` as a monotonically sequenced SHA-256 hash chain signed by a local Ed25519 private key (`provenance/signing-key.pem`).

---

## 7. Knowledge Studio, SOTA Hybrid RAG, OCR, and Dual Org RBAC

### Why It Exists
Teams have three distinct kinds of local files that ordinary RAG lumps together dangerously:
1. **Readable reference docs** (`.md`, `.txt`, `.csv`, `.pdf`, Office files) that should return grounded passages with citations.
2. **Confidential / private documents** (contracts, keys, HR notes, scratch session files) that the model or a teammate must either never see at all (`denied`) or only see SHA-256 existence metadata for (`execute_without_view`).
3. **Executable scripts** (`.py`, `.js`, `.ts`, `.sh`, `.ps1`, etc.) that engineers want the agent or teammates to **run** cleanly by function name without dumping raw source code into unrelated RAG search answers (`execute_only`).

### Navigating Knowledge (`/files`)
- **Top panel:** Standard Workspace file explorer (browse paths, create folders, download, delete inside granted project roots).
- **Knowledge Studio (`SOTA LOCAL KNOWLEDGE & ORG RBAC`):**
  1. Select collection in the top-right dropdown (`Personal library` or any granted Project ID).
  2. Review metric strip: indexed documents, executable assets, chunks, 32x Binary Quantization status, quarantined docs, and RBAC shielded docs.

### How the SOTA Hybrid Retrieval Engine Works (`origo_runtime/rag.py`)
1. **AST & Contextual Chunking:**
   - Markdown / PDFs / text: Splits near structural boundaries (max `1100` chars, `180` overlap, up to `3000` chunks/doc), tracks `#` / `##` / `###` headings and `[Page N]` markers, and prepends `[Context: filename | section]` breadcrumbs before FTS5/embedding indexing while preserving exact character spans.
   - Python `.py` files: Uses Python `ast.parse` on files up to `500,000` chars to chunk cleanly by top-level `class` / `def` / `async def` and extract static callable signatures (`entrypoints`) without executing any code.
2. **1-Bit Binary Quantization (`32x` Vector RAM Compression):**
   - Stores sign-bit packed hex (`bq_hex`) alongside embeddings. When `> 96` embedded chunks exist, runs fast bitwise Hamming similarity to shortlist top candidates (`max(240, limit * 32)`), then rescores with exact float32 cosine similarity.
3. **Hybrid Ranking Pipeline:**
   - **SQLite FTS5 BM25** (`weight: 2.2 filename, 1.0 text`) + **Dense Vector Similarity** fused with **Reciprocal Rank Fusion (RRF)** (`0.54` lexical + `0.46` dense).
   - **Multi-Signal Reranker:** Term coverage (`0.34`), exact normalized phrase match (`0.22`), ordered bigram term-proximity within 8 tokens (`0.14`), filename match (`0.08`), section/heading boosts, plus dense cosine (`0.26`).
   - **Maximal Marginal Relevance (MMR):** Selects diverse top passages (`lambda = 0.78`, pruning `> 0.90` Jaccard overlap) and optionally stitches adjacent chunks `[idx - 1, idx, idx + 1]` (`include_context=True`).
4. **Automatic Secret Hygiene:**
   - Refuses secret filenames (`.env*`, `.pem`, `.key`, `.p12`, `.pfx`, `credentials.json`, `secrets.json`, `id_rsa`, `.indra-canary.txt`, etc.) and blocked directories (`.ssh`, `.aws`, `.azure`, `.gnupg`, `.kube`, `.docker`, `secrets`).
   - Redacts inline API key/token patterns (`_SECRET_PATTERNS` for OpenAI, Stripe, GitHub, AWS, Hugging Face, Slack, Google, JWTs, private key blocks, URL passwords) before writing chunks.

### Step-by-Step: Uploading Files, Folders, Code, and OCR Images
In **Upload files or entire folders with OCR, Code-Exec routing, and RBAC**:
1. **Choose `Indexing Mode`:**
   - `Smart Auto (Docs->RAG, Code->Exec Only)` (**Recommended**): Routes documents to RAG citations and routes code extensions (`.py`, `.js`, `.ts`, `.tsx`, `.jsx`, `.sh`, `.bat`, `.ps1`, `.sql`, `.java`, `.c`, `.h`, `.cpp`, `.hpp`, `.rs`, `.go`) automatically to `execute_only`.
   - `RAG Knowledge + Citations`: Forces text chunk indexing + citations.
   - `Code Execution Only (No RAG)`: Registers static AST entrypoints & SHA-256 hash; does NOT create prose chunks (`chunks = []`), keeping code out of semantic/BM25 text answers.
   - `Code AST RAG + Execution`: Indexes code with AST chunking AND registers runnable entrypoints.
2. **Set Default Dual Permissions Before Upload:**
   - **Agent Permission:** `read_allowed (full text + cite)`, `execute_without_view (no raw text)`, `execute_only (runnable asset only)`, or `denied (SQL-blocked)`.
   - **Fellow Org Worker (Peer):** `denied (private to this PC)`, `execute_without_view (SHA-256 only)`, `execute_only (run tool, hide code)`, or `read_allowed (shared with peers)`.
3. **Optional Toggles:**
   - **`Enable OCR (images & scanned PDFs via Qwen2-VL / local OCR)`:** Supports `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tif`, `.tiff` and scanned PDF pages (`< 24` native chars extracted). Local OCR chain (`origo_runtime/document_extract.py`):
     1. Configured local vision endpoint (`INDRA_OCR_ENDPOINT` or `http://127.0.0.1:8100/v1`, model `origo-vision` / `Qwen2-VL-OCR-2B-Instruct`).
     2. External CLI (`INDRA_OCR_COMMAND` or local `tesseract`).
     3. Embedded PNG metadata (`ocr_text`, `description`, `title`, etc.).
     *PDF Security Note:* PDF extraction requires setting `INDRA_ALLOW_UNSANDBOXED_PDF=true` explicitly because PDF parsing is disabled by default until you trust the source files.
   - **`Structured LLM Parse (read_allowed files only)`:** Opt-in toggle that uses your active configured model to store a concise 2-sentence factual entity/topic summary alongside the document (disabled automatically on `execute_only` or non-`read_allowed` docs so private content never leaves the machine).
4. **Click `Choose files` or `Choose folder (preserve tree)`:**
   - `Choose folder (preserve tree)` uses recursive directory selection (`webkitdirectory`) and preserves sanitized relative paths (`relative_paths`, up to `128` files per batch, `<= 7 MiB/file`, `<= 64 MiB/batch`) so prefix rules like `docs/secret` or `scripts/finance` protect nested files immediately on upload!

### Dual Org RBAC Matrix (`Agent` vs `Fellow Org Workers`)

| Tier | Search Results Returned to Caller | SQL Enforcement | Execution Asset Behavior |
| --- | --- | --- | --- |
| `read_allowed` | Full chunk text + `[R1]` citation + neighbor context + SHA-256 prefix | Ranked normally | Visible in `/knowledge/executables` and inspectable/runnable |
| `execute_without_view` | Metadata, citation ID, score, and `text_sha256_16` ONLY; raw text shown as `[Raw text shielded by execute_without_view policy]` | `CASE WHEN doc_id IN (_rag_ewv_tmp) THEN '' ELSE c.text END` strips raw `c.text` before Python sees it | Runnable / metadata-inspectable; tracebacks sanitized (`_sanitize_ewv_stderr`) |
| `execute_only` | Registered ONLY as runnable tool/code asset; excluded from prose citations | Treated as shielded in text projection | Listed with AST entrypoints + SHA-256; tracebacks sanitized on error |
| `denied` | **Zero hits, zero metadata, zero filename hints** | Excluded via `NOT IN (_deny_sub)` BEFORE BM25 / vector ranking | Excluded from executable listings and returns HTTP `403` |

**Fail-Closed Defaults (`origo_runtime/rag_acl.py`):**
- **Agent (`actor="agent"`):** If NO ACL rules exist yet, defaults to `read_allowed`. Once you add at least one ACL rule, unlisted paths fail closed to `execute_without_view`.
- **Org Peer (`actor="peer"`):** **ALWAYS fails closed to `denied`** unless an explicit matching rule grants `peer_tier` (`read_allowed`, `execute_without_view`, or `execute_only`).
- **Session Isolation (`personal_temp/<session_id>/`):** Documents scoped to a temporary session are **never** readable by peers or other chat sessions.

You can manage rules either by **prefix** (longest prefix match wins, under `Org RBAC & Dual Permission Matrix (Agent + Fellow Org Workers)` -> click **`Save Prefix Policy`** or **`Delete`**) or **per document** using the inline `Agent: ...` and `Peer: ...` dropdowns on every document card. You can also edit **Freshness & Review** metadata (`family`, `version`, `owner`, `effective_date`, `review_due`, status `unreviewed` / `current` / `superseded`, **`Save reviewed metadata`**) and click **`Export local review digest`** under **`Source review`**.

---

## 8. Connected Indras (Team Peer Collaboration)

### Why It Exists
RBAC only reaches its full potential in multi-user engineering teams. **Connected Indras** (`Peers` -> `/peers`) lets two or more coworkers link their Indra workstations directly without a central cloud proxy, query each other's shared org knowledge, and execute approved project scripts remotely while keeping private files invisible on disk.

### Step-by-Step Team Setup (`Peers` -> `/peers`)

#### On Workstation A (Sharer / Host Coworker):
1. **Open `Peers` (`/peers` -> `Connected Indras & Org Collaboration`).**
2. **Section 1 (`1. Workstation Identity & Peer Invite`):**
   - Set your `Workstation name` (e.g. `Khatri-Workstation`) and `Organization name` (e.g. `Origo Labs`) and click **`Save Node Name`**.
   - First configure **Knowledge RBAC** (`/files`) for any folders you want coworkers to see (`Peer` tier = `read_allowed`, `execute_only`, or `execute_without_view`). Remember: **everything unlisted stays `denied` to peers by default.**
   - Enter a `Teammate label` (e.g. `Frontend Lead`) and your reachable **Advertised URL** (your LAN IP + dashboard port like `http://192.168.1.25:57024`, or your Tailscale `https://...ts.net` origin), then click **`Mint Invite Bundle`** (UI invites use default `org_scope: "org_member"`; `read_only` / `query_only` scopes can be minted via `POST /api/peers/invite` to block remote execution with HTTP `403`).
   - Click **`Copy Bundle`** to share the generated `indra-invite://...` bundle privately (or click **`Revoke`** anytime; peer databases store only the SHA-256 hash of `indra-peer-...` tokens, with expiration and max handshake limits).

#### On Workstation B (Teammate):
1. **Open `Peers` (`/peers`).**
2. **Section 2 (`2. Connect a Teammate's Indra`):**
   - Paste the `indra-invite://...` bundle (or enter teammate name, Peer URL, and `indra-peer-...` token manually).
   - Click **`Connect & Verify Handshake`**. Indra sends an authenticated handshake (`POST /api/peers/rpc/ping`) to verify node identity, org scope, and reachable latency.
   - Use **`Select`**, **`Ping`**, or **`Remove`** on connected peer cards anytime.

#### Using Connected Indras Together:
1. **Section 3 (`3. Cross-Indra Org Knowledge Query (RBAC Enforced)`):**
   - Pick a connected peer from the dropdown, type your question, and click **`Query Peer`**.
   - Peer A enforces `actor="peer"` SQL RBAC plus a double fail-closed serializer check (`hermes_cli/web_routers/peers.py`).
   - Your teammate's UI receives `read_allowed` passages, `[Raw text stripped on peer under execute_without_view]` attestations (with `sha256_16` proof), and a `sha256_receipt` showing `Shielded Denied` and `EWV Redacted` counts.
2. **Section 4 (`4. Peer Execution-Only Assets & Federation Audit`):**
   - Click **`Load Peer Tools`** for the selected peer to see scripts whose `peer_tier` permits discovery (`execute_only`, `execute_without_view`, or `read_allowed`).
   - Click **`Inspect AST`** (`mode="inspect"`) to view function names, argument lists, docstrings, and on-disk SHA-256 hashes without reading source code.
   - Click **`Run <entrypoint>()`** (`mode="run_entrypoint"`) to execute a permitted Python function remotely inside an isolated `python -I` subprocess (25s timeout, sanitized single-exception-type stderr if `execute_only` / `execute_without_view` so tracebacks never leak source lines).
   - *Security Boundary:* Remote `run_entrypoint` calls targeting the default `"library"` collection are rejected with HTTP `403` before DB lookup; assign execution scripts to an explicit project workspace or use `Inspect AST`. Invites created with `org_scope` set to `read_only` or `query_only` also return HTTP `403` on execution attempts.
   - Both workstations record inbound and outbound events in **Federation Audit**.

---

## 9. Nexus and Proof, Scheduler, Skeptic Verifier, Failure Museum, and Telegram

### Why It Exists
`Nexus & Proof` (`/nexus`) brings together four layers that turn probabilistic LLM completions into auditable engineering work:
1. **Speed & Cost Telemetry:** Measures live latency (`ttft_ms`), throughput (`tokens_per_sec`), token caching (`cached_tokens`), and estimated spend vs frontier baselines (`is_mock=1` synthetic demos are strictly excluded from live KPIs).
2. **Local-to-Cloud Scheduled Task Runner:** Lets you run automated workspace/knowledge audits locally first (keeping restricted secrets off the wire) and burst reasoning to **Fireworks Nexus** or your configured provider.
3. **Independent Skeptic Verifier:** Never lets a Builder agent grade its own homework.
4. **Living Failure Museum + Shareable Proof Cards + Telegram 1-Tap Approvals:** Learns from every catch and delivers cryptographic proof directly to desktop and Telegram.

### Step-by-Step Walkthrough (`Nexus & Proof` -> `/nexus`)

#### 1. Live KPI Cards & Benchmark Summary
- **Nexus Speed (`LIVE TOKENS / SEC`):** Average tokens/sec across real (`is_mock=0`) burst calls.
- **Savings vs Frontier (`ESTIMATED SAVINGS`):** Cumulative savings and spend (`nexus_telemetry`).
- **Safety & Museum (`PREVENTIONS`):** Total Failure Museum preventions, active RBAC shields, and Skeptic catches.
- **Harness Level (`HARNESS SCORE`):** Deterministic `0-100` score broken down into Verification (45 pts), Prevention (20 pts), RBAC Security (15 pts), and Nexus Speed (20 pts), rated from `Bootstrap` -> `Guarded Active` -> `Verified Production` -> `Sovereign Apex`.
- **Observed Buildathon Benchmarks:** Live summary read from `outputs/TBENCH_MUSE_EMBER_RESULTS.json` / benchmark snapshots.

#### 2. Local-to-Cloud Cron Scheduler & Live / Demo Runs
1. Fill out:
   - **Name:** e.g. `Daily Chief-of-Staff Brief`
   - **Cron expression:** standard 5-field cron (e.g. `0 9 * * *`) or `manual` / `@once`
   - **Provider:** `Active Profile Config (Models & Keys)` (`auto`), `Fireworks Nexus`, `OpenRouter`, `Requesty Router`, `Local Gateway`, or `Hosted Endpoint`
   - **Model override:** Optional model ID (when Fireworks is configured, shortcut buttons appear for `Use Nexus Auto (Open-Weight)` and `Use Nexus Auto (Open + Claude/GPT)`)
   - **Task prompt:** Instructions for the scheduled run
   - Checkboxes: `Require approval` (creates a 1-Tap Approval request) and `Notify Telegram` (sends Proof Card / approval prompt to Telegram when configured).
2. Click **Save Schedule**.
3. On any saved schedule card, click:
   - **`Run Now`** -> Runs the live pipeline against your configured provider:
     - **Step A:** Gathers local workspace file SHA-256 hashes + RAG context through `rag_acl.py` (`denied` omitted, `execute_without_view` raw text stripped locally).
     - **Step B:** Injects top `<= 3` matching **Living Failure Museum** lessons (`<= 300` tokens total).
     - **Step C:** Runs the **Builder** pass.
     - **Step D:** Runs the **Independent Skeptic Verifier** (`agent/skeptic_verifier.py`), passing ONLY the user goal + actual tool traces + test exit codes + disk SHA-256 hashes.
       - Enforces structured JSON (`VERIFIED | NEEDS_FIX | ABSTAIN` + `HIGH | MEDIUM | LOW`).
       - Uses `response_format={"type": "json_object"}` when supported.
       - If deterministic local tests already exited non-zero, skips wasting an LLM Skeptic call and goes straight to at most **1 bounded auto-fix loop** with exact error diagnostics. If still failing or missing proof, degrades honestly to `ABSTAIN` and logs to the Failure Museum.
     - **Step E:** Writes `EVIDENCE.md` and builds a SHA-256 **Proof Card**.
     - **Step F:** Records the run in `state.db`, creates a 1-tap approval entry if requested, and pushes the summary to Telegram.
   - **`Offline Demo`** -> Executes the exact same A-F pipeline deterministically offline with `is_mock=True`, labeling the Proof Card clearly as `OFFLINE DEMO` and excluding it from live speed/savings KPIs.

#### 3. Shareable SHA-256 Proof Card, 1-Tap Approvals, and Failure Museum
- **Shareable SHA-256 Proof Card:** Displays the Mode (`Live Run` vs `OFFLINE DEMO`), Verdict badge (`VERIFIED`, `NEEDS_FIX`, `ABSTAIN`), Confidence, Tests Passed, Speed (`tok/s` + `ttft_ms`), Cost/Savings, Mistakes Prevented, RBAC Leaks Blocked, `SHA-256 Receipt` hash, and full Markdown card. Click **Generate Latest** to compute from the latest run or **Copy Proof Markdown** to share in PRs, Slack, or release notes.
- **1-Tap Nexus Approvals:** Review pending side-effect requests and click **1-Tap Approve** or **Reject** (also surfaced in Telegram when enabled).
- **Living Failure Museum (`GET /api/failure-museum`):** Inspect captured lessons (`tool_error`, `circuit_trip`, `skeptic_catch`, `policy_block`), how many times each signature was seen (`times_seen`) vs prevented (`times_prevented`), estimated seconds saved, root cause, and exact fix rule injected into future prompts.

---

## 10. Integrations, Automations, Skills, MCP, Runtime, Phone Access, and CLI

### Messaging Integrations (`More` -> `Integrations` / `/channels` & `/pairing`)
- **Telegram:** Enter `TELEGRAM_BOT_TOKEN` (from `@BotFather`, validated format `<digits>:<token>`) and comma-separated numeric `TELEGRAM_ALLOWED_USERS` user IDs, or run the built-in Telegram onboarding flow. Once gateway is running, Indra receives tasks and pushes Nexus Proof Cards + 1-Tap Approval prompts to your Telegram chat.
- **WhatsApp (`whatsapp-bridge`):** Includes QR-code pairing flow inside `Integrations`.
- **Slack & Custom Gateways:** Configure `SLACK_BOT_TOKEN` (`xoxb-...`) and `SLACK_APP_TOKEN` (`xapp-...`), and approve/revoke unknown callers on **Pairing** (`/pairing`).

### Automations & Webhooks (`More` -> `Automations` / `/cron` & `/webhooks`)
- Build recurring scheduled agent prompts with the visual **Schedule Builder** (`ScheduleBuilder.tsx`), start from **Automation Blueprints**, choose delivery targets (`local`, `telegram`, etc.), pause/resume jobs, or inspect past run transcripts.
- Configure inbound **Event hooks** (`/webhooks`) and cron webhook firing (`/api/cron/fire`).

### Capabilities & Connectors (`Skills` / `/skills`, `Extensions` / `/plugins`, `Tool connectors` / `/mcp`)
- **Skills (`/skills`):** Inspect installed markdown skills, toggle them per profile, search skills hubs, run security scans before trusting third-party skills, or author custom skills.
- **Tool Connectors (`/mcp`):** Install MCP servers from the catalog or add custom stdio/HTTP MCP servers, run `Test` probes, and manage OAuth authentication flows.
- **Profiles (`/profiles`):** Create separate isolated agent profiles (each with its own `config.yaml`, `SOUL.md` persona, API keys, knowledge DB, and model defaults), export/import profiles, and switch active profiles from the UI.

### Runtime Operations (`Runtime` -> `/system`) & Settings (`Settings` -> `/config`)
From **Runtime** (`/system`):
- Inspect live CPU, System RAM, and Gateway status.
- Run **Doctor** diagnostics and **Security Audit**.
- Create downloadable **Backup** `.zip` archives and upload/restore from backup.
- Inspect or prune git-like file **Checkpoints** (`/rollback` recovery points).
- Manage credential pools (rotate multiple keys per provider) and shell hooks (requiring explicit command paths and user consent).
- Open `Origo Console` or **Reset memory** when needed.

### Phone Pairing & Tailscale Remote Access (`Origo -> Phone pairing...` menu & `enable_remote_tailscale.ps1`)
Indra **never** binds beyond `127.0.0.1` by default. To check status or approve tasks from your Android phone (`android/OrigoRemote`) outside home:
1. Install Tailscale on both your Windows PC and your phone, signed into the same private tailnet with restrictive Tailscale ACLs.
2. Either use the Electron top menu **Origo -> Phone pairing...** (`origo-desktop/phone-window.cjs`) OR run `.\enable_remote_tailscale.ps1` from PowerShell after reading `REMOTE_ACCESS.md` and `docs/SECURITY_MODEL.md`.
3. Sign in with your generated high-entropy token (`INDRA_REMOTE_ACCESS_TOKEN`); sessions expire after 12 hours.
4. Disable immediately anytime via **Phone pairing -> Disable** or `.\enable_remote_tailscale.ps1 -Disable`.

### Command-Line Interface (`Indra-CLI.cmd` / `hermes_cli.main`)
Use `Indra-CLI.cmd` (in a release build) or `.indra-python\Scripts\python.exe -m hermes_cli.main` (from `indra/SIH-26/hermes-agent`) for terminal automation:
- `chat` (or no args): Interactive CLI session
- `setup` / `login` / `logout` / `auth`: Configure providers and credentials
- `model` / `moa` / `fallback`: Inspect and assign primary, Mixture-of-Agents, and fallback models
- `status` / `doctor` / `security` / `verify`: Check health, run security checks, and verify installations
- `gateway`: Manage the messaging gateway (Telegram / WhatsApp / Slack)
- `cron` / `webhook` / `send`: Manage scheduled automations and outbound messages
- `peer` / `project` / `kanban`: Manage peers, scoped project workspaces, and kanban specs
- `skills` / `plugins` / `mcp` / `tools` / `approvals` / `memory` / `config`: Manage extensions, permissions, and memory
- `backup` / `checkpoints` / `import` / `dump` / `sessions` / `insights` / `logs` / `profile`: Backup, inspect usage insights, and switch profiles.

---

## 11. Verified Benchmarks and Reproduction Commands

All benchmark results below are recorded directly in the repository (`outputs/`):

### 1. Official Dockerized Terminal-Bench (`terminal-bench@2.0`, Harbor `0.28.0`)
Verified Stage 2 head-to-head comparison (`10` tasks: `3` Easy, `4` Medium, `3` Hard) run inside official Harbor Docker containers on `freeai` (`https://www.freeai.com/api/v1`, model `auto/coding:free`) with strict all-tests-pass official verifier grading (`reward >= 1.0`, zero partial credit):

| Metric | Baseline (`--arm baseline`) | Indra Harness (`--arm indra`) | Delta |
| --- | ---: | ---: | ---: |
| Resolve Rate (%) | `4/10` (`40.0%`) | `5/10` (`50.0%` strict; `5/9` = `55.6%` verifier-completed) | `+10.00%` |
| Hard Tasks Resolved | `0/3` | `2/3` (`fix-code-vulnerability`, `configure-git-webserver`) | `+2` |
| Skeptic Catches / Auto-Fixes | `0 / 0` | `12 / 7` (`2` auto-fixes flipped failing trials to `PASS`) | `+12 / +7` |
| Failure Museum Preventions | `0` | `5` (`~340s` estimated time saved) | `+5` |
| Tool Errors | `2` | `4` | `+2` |
| CircuitBreaker Trips | `0` | `0` | `0` |

*Notes:* Full per-task breakdown and exception notes (`overfull-hbox` 60s timeout; `openssl-selfsigned-cert` agent `VERIFIED` before 900s Harbor verifier timeout) live in `outputs/OFFICIAL_TBENCH_REPORT.md` and `outputs/OFFICIAL_TBENCH_RESULTS.json`.

Reproduce the Stage 2 10-task ablation (with API key set in env, e.g. `FREEAI_API_KEY` or `FIREWORKS_API_KEY`):
```powershell
.\.tbench-venv\Scripts\python.exe scripts\indra_tbench_agent.py --arm both --provider freeai --model auto/coding:free --tasks fix-git,cobol-modernization,overfull-hbox,log-summary-date-ranges,sqlite-db-truncate,sanitize-git-repo,openssl-selfsigned-cert,cancel-async-tasks,fix-code-vulnerability,configure-git-webserver --n-concurrent 1
```

Scale to all `89` official `terminal-bench@2.0` tasks:
```powershell
.\.tbench-venv\Scripts\python.exe scripts\indra_tbench_agent.py --arm both --provider freeai --model auto/coding:free --all --n-concurrent 1
```

### 2. SOTA Local RAG & Dual-RBAC Benchmark (`outputs/SOTA_RAG_BENCHMARK.md`)
Reproducible via `scripts/bench_sota_rag.py`:
- Engine: `origo-sota-hybrid-rag`
- Vector Compression: `32x` (1-bit Binary Quantization)
- Execute-Only Python Isolated from Prose RAG: `True`
- `Recall@3` / `MRR@3`: `1.0` / `1.0`
- RBAC Secret Leaks: `0` (vs `1` on naive unfiltered baseline)
- Avg Query Latency: `11.57 ms`

### 3. Verified Codebase Regression Checks (`outputs/PHASE6_ARCHITECTURE_AND_BENCHMARK_REPORT.md`)
- **Backend Python Suite:** `143` tests passed in `40.335s` (`0` failed, `0` skipped) including Phase 6 & 6B federation, Dual RBAC, OCR, 1-bit BQ + MMR, and approval sync tests.
- **Frontend Production Build:** `npm run typecheck` (`0` errors), targeted `vitest` (`20/20` passed across `ChatSidebar.test.tsx`, `workspace-api.test.ts`, `clipboard-usage.test.ts`), and `tsc -b && vite build` to `hermes_cli/web_dist`.
- **Node Desktop Suite:** `17/17` tests passed in `origo-desktop/*.test.cjs` + `tests/phone-window.test.cjs`.

---

## 12. Troubleshooting and Known Boundaries

- **Chat says "The selected model is not connected":**
  Open the connection pill at the top of **Chat**, **Keys** (`/env`), or **Models** (`/models`) to verify your API key/base URL or start your local inference server (`Ollama` / `start_origo_cpp.ps1`). Check `logs/origo-product-backend.log` if the local Python backend fails to start.
- **PDF upload fails in Knowledge Studio:**
  Local PDF text extraction is fail-closed by default. Set `INDRA_ALLOW_UNSANDBOXED_PDF=true` in your environment before launching if the PDFs come from trusted sources. Scanned/image-only PDFs also require checking `Enable OCR` with either local vision (`Qwen2-VL-OCR-2B` on `:8100/v1` / `INDRA_OCR_ENDPOINT`) or Tesseract installed.
- **Peer cannot connect (`401` / connection error):**
  Confirm both PCs share a LAN or Tailscale network, use the exact **Advertised URL** shown/hosted by the sharer's running desktop port, confirm the `indra-invite://` bundle has not expired or been revoked, and check Windows Firewall rules if connecting over LAN.
- **Peer execution returns `403 Forbidden`:**
  Expected fail-closed RBAC behavior when: (a) the file's `Peer` tier is `denied`, (b) the invite `org_scope` is `read_only` / `query_only`, or (c) `run_entrypoint` was attempted against the default `"library"` collection instead of an explicit project workspace.
- **Docker Sandbox says unavailable:**
  Start **Docker Desktop** on Windows and wait until `docker info` succeeds, then refresh **Sandbox** (`/sandbox`).
- **Live Nexus KPI card still reads `0` after clicking `Offline Demo`:**
  By design. `Offline Demo` rows write `is_mock=1` and display an explicit `OFFLINE DEMO` badge so synthetic tests never pollute real `Nexus Speed` or `Savings vs Frontier` telemetry. Run a live schedule (`Run Now`) with a configured API key to record live KPIs.
- **Security Certification Boundary:**
  Indra is a local-first workstation software build with unit, integration, and container benchmark coverage; it has not undergone independent third-party penetration testing or formal security certification. Review `docs/SECURITY_MODEL.md` and `docs/SECURITY_AUDIT_1.7.2.md` before exposing remote phone access or untrusted files.
