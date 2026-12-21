# Indra Setu Modules & Code Map

This reference maps every active directory and key file in the cleaned repository.

## Component Dependency Diagram

```mermaid
flowchart TD
    Launch["start_origo.bat / start_origo_auto.ps1"] --> Desktop["origo-desktop/ (Electron)"]
    Desktop --> WebServer["indra/SIH-26/hermes-agent/hermes_cli/web_server.py"]
    Desktop --> OrigoRT["origo_runtime/"]
    WebServer --> Routers["hermes_cli/web_routers/*"]
    WebServer --> WebDist["hermes_cli/web_dist (built from web/src)"]
    WebServer --> Gateway["tui_gateway/server.py"]
    Routers --> Nexus["agent/nexus_scheduler.py + fireworks_nexus.py + skeptic_verifier.py + failure_museum.py"]
    Routers --> OrigoRT
    Gateway --> Core["run_agent.py + agent/*"]
    Core --> Tools["tools/* (approval, tool_output_limits, file_tools, terminal_tool, lazy_deps)"]
    Core --> Plugins["plugins/* (indra_content_guard, indra_chat_title, security-guidance)"]
    Plugins --> OrigoRT
    VSCode["integrations/vscode-indra/"] -. "HTTP bridge" .-> Routers
```

## Directory Breakdown

### Root Launchers & Metadata
- `start_origo.bat` / `start_origo_auto.ps1`: Primary Windows launcher starting local runtime, dashboard server, and Electron window.
- `start_origo_cpp.ps1`: Optional helper to start a local `llama-server.exe` backend.
- `start_origo_local.ps1`: Optional launcher configured for a local Ollama profile.
- `VERSION`: Release version (`2.0.0-setu`).
- `AGENTS.md`, `SOUL.md`, `TOOLS.md`: Agent identity, operating principles, and tool usage rules.
- `LICENSE`, `NOTICE.md`, `SECURITY.md`, `CONTRIBUTING.md`: Licensing, attribution, security reporting, and contribution rules.
- `requirements*.txt`: Release and local-runtime Python dependency manifests.

### `origo-desktop/` (Electron Shell)
- `main.cjs`, `entry.cjs`: Window creation, backend spawn lifecycle, graceful shutdown.
- `local-startup.cjs`, `product-paths.cjs`: Profile home resolution and startup health checks.
- `phone-window.cjs`, `phone-setup.*`, `phone-preload.cjs`: Phone companion pairing window.
- `workspace-native.cjs`, `workspace-preload.cjs`: Native OS folder picker and file dialogs.
- `startup.html`, `startup-logo.png`: Branded splash screen shown while backend initializes.
- `*.test.cjs`: Node unit tests for startup, paths, and native workspace helpers.

### `origo_runtime/` (Trust, RAG, Peers & Audit Layer)
- `audit.py`: Transactional SHA-256 hash-chained event log signed with Ed25519 (`provenance/events.sqlite3`).
- `content_guard.py`: Per-(session, turn) exposure ledger and `before_tool` / `screen_result` enforcement (respects Turbo Mode with audit entry).
- `content_safety.py`: Offline prompt-injection/instruction scanner used by RAG ingest and tool screening.
- `rag.py`: Local hybrid RAG engine (FTS + binary-quantized embeddings + quarantine filtering).
- `rag_acl.py`: Org RBAC engine (`read_allowed`, `execute_without_view`, `execute_only`, `denied`) with peer-tier support.
- `canaries.py`: Secret canary registration and outbound veto checks.
- `peers.py` (with router `web_routers/peers.py`): LAN peer identity, invite tokens, and tier-scoped RPC.
- `workspace.py`: Profile-scoped workspace registry linking RAG, ContentGuard, AuditLog, and project grants.
- `personal_memory.py`: Secret-scrubbing checks and user preference memory.
- `sqlite_safety.py`: Safe SQLite connection wrapper with busy timeout handling.
- `phone_config.py`, `process_lifetime.py`, `verified_vllm.py`: Companion config, Windows job lifetime safety, and local runtime checks.

### `indra/SIH-26/hermes-agent/` (Core Agent & Dashboard)
- `run_agent.py`: Main `AIAgent` class orchestrating turns, callbacks, and guardrail halts.
- `agent/`:
  - `agent_init.py`: Model, toolset, guardrail, and session state initialization.
  - `chat_completion_helpers.py`: Request building, streaming, and `_configured_temperature_for_model`.
  - `transports/chat_completions.py`: OpenAI-compatible wire formatting, message sanitization, and reasoning gating.
  - `reasoning_params.py`: Default-False `supports_reasoning` gate.
  - `image_routing.py`: `_lookup_supports_vision` override and capability probes.
  - `tool_executor.py`: Sequential/parallel tool execution, middleware hooks, and blocked-call guardrail forwarding.
  - `tool_guardrails.py`: Per-turn loop detection, identical-call dedupe stubs, loop caps, and `record_blocked_call`.
  - `turn_tool_round.py`: Tool round finalization and immediate break on `halt_decision`.
  - `fireworks_nexus.py`: Dynamic local/free/cloud provider target resolution (`is_loopback_base_url`, `describe_nexus_config`), Phase 4A sanitization, and `nexus_telemetry` persistence.
  - `nexus_scheduler.py`: Local-to-cloud schedule runner (Steps A-F), `collect_live_evidence_and_sessions`, and dashboard aggregation.
  - `skeptic_verifier.py`: Independent verification pass with 1 bounded auto-fix retry.
  - `failure_museum.py`: Failure capture, token-capped guardrail recall (`<= 300` tokens), and prevention counters.
  - `auto_evidence.py`: Signed `EVIDENCE.md`, Proof Card generation, and Harness Level scoring.
- `tui_gateway/`:
  - `server.py`: WebSocket chat session hub, `_make_agent` toolset resolution, vision gating, and `browser_guidance` gating.
  - `methods_config.py`, `methods_config_set.py`, `methods_session.py`: Live config/session RPC methods.
- `hermes_cli/`:
  - `web_server.py`: FastAPI application mounting all routers and static `web_dist`.
  - `web_routers/nexus.py`: `/api/nexus/*`, `/api/failure-museum`, `/api/proof-card`, `/api/rag/acl`.
  - `web_routers/peers.py`, `indra_workspace.py`, `indra_settings.py`, `indra_voice.py`, `models.py`, `files.py`, `sessions.py`, `config_env.py`, `status.py`, `vscode_bridge.py`: Feature API routers.
  - `plugins.py`: Plugin hook dispatcher (includes Turbo bypass logging for `approve` directives).
  - `config.py`: mtime/size-cached YAML config loader and atomic writer.
- `tools/`:
  - `approval.py`: Central approval engine (`is_turbo_mode_active`, `audit_turbo_bypass`, YOLO/session/always/smart gates, hardline floors).
  - `file_tools_write_guards.py`: Sensitive-path, binary-document, protected-instruction (`AGENTS.md`, etc.), and SSH config guards.
  - `lazy_deps.py`: Optional dependency policy (`offline`, `artifactory`, `public`) and installer gate.
  - `tool_output_limits.py`: mtime/size hot-reloading limits for `max_bytes`, `max_lines`, and `max_line_length`.
  - `budget_config.py`, `tool_result_storage.py`: Context-scaled spillover budgets.
  - `terminal_tool.py`, `file_tools.py`, `code_execution_tool.py`, `memory_tool.py`: Core agent tools.
- `plugins/`:
  - `indra_content_guard/`: Wires `ContentGuard` and `canaries` onto lifecycle hooks.
  - `indra_chat_title/`: Safe current-chat rename tool with approval gate.
  - `security-guidance/`: Pattern-based write warning/block hook.
  - `model-providers/custom/`: Profile for Ollama, llama.cpp, vLLM, and custom OpenAI-compatible servers.
- `web/src/`: React 19 + TypeScript + Vite dashboard UI (`App.tsx`, `pages/ConversationPage.tsx`, `pages/NexusPage.tsx`, `pages/PermissionsPage.tsx`, `pages/PeersPage.tsx`, `pages/FilesPage.tsx`, `pages/ModelsPage.tsx`, etc.).

### Other Active Directories
- `integrations/vscode-indra/`: VS Code extension providing side-by-side Accept/Reject diff review over HTTP.
- `packaging/`: Windows build scripts and MiniLM embedding license/manifest files.
- `scripts/`: Active packaging, benchmark, canary, model inspection, and setup utilities.
- `skills/`: Bundled reusable skill definitions (`SKILL.md`).
- `tests/`: Automated `unittest` suites covering trust guards, RAG ACL, Nexus, Turbo Mode, peer federation, database safety, and VS Code bridge.
- `data/`: Local runtime state (ignored by git). Live profile lives in `data/indra-auto-home/`.
