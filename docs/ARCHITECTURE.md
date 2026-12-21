# Indra Setu Architecture

Indra Setu is a **local-first, loopback-bound workstation** with three cooperating runtime processes launched by `start_origo.bat` / `start_origo_auto.ps1`.

## 1. Process Topology

```mermaid
flowchart TB
    subgraph Desktop["Electron Desktop (origo-desktop)"]
        Main["main.cjs (window, lifecycle, tray)"]
        UI["React SPA (hermes_cli/web_dist)"]
        Main --> UI
    end

    subgraph Runtime["Local Runtime (python -m origo_runtime)"]
        Rag["RAG Engine (rag.py) + Org RBAC (rag_acl.py)"]
        CG["ContentGuard (content_guard.py)"]
        Audit["AuditLog Ed25519 Chain (audit.py)"]
        Peers["LAN Peer Mesh (peers.py)"]
        Canary["Vault Canaries (canaries.py)"]
    end

    subgraph Backend["Dashboard & Agent Server (hermes_cli.main dashboard)"]
        FastAPI["FastAPI Server (hermes_cli/web_server.py)"]
        Routers["Web Routers (nexus, peers, indra_workspace, models, files, logs, sessions)"]
        GW["WebSocket Gateway (tui_gateway/server.py)"]
        Agent["AIAgent (run_agent.py + agent/*)"]
        Tools["Tool Suite (terminal, file, code_execution, skills, memory)"]
        FastAPI --> Routers
        FastAPI --> GW
        GW --> Agent
        Agent --> Tools
    end

    subgraph Storage["Local Profile Home (data/indra-auto-home)"]
        CFG["config.yaml + nexus_policy.json + .env"]
        SDB["state.db (sessions, messages, nexus_*, failure_museum)"]
        VEDB["verification_evidence.db (edited-file receipts)"]
        EVDB["provenance/events.sqlite3 (signed audit chain)"]
        CGDB["workspace-data/content-guard.sqlite3"]
        KDB["workspace-data/knowledge/* + peers.sqlite3"]
    end

    UI -- "HTTP /api/* & WS /api/ws" --> FastAPI
    Routers --> Runtime
    Agent --> CG
    Agent --> SDB
    Agent --> VEDB
    CG --> CGDB
    Audit --> EVDB
    Rag --> KDB
    Peers --> KDB
    Backend --> CFG
```

## 2. End-to-End Request Lifecycle (Chat Turn)

```mermaid
sequenceDiagram
    actor User
    participant UI as ConversationPage.tsx
    participant GW as tui_gateway/server.py
    participant AG as AIAgent (run_agent.py)
    participant EX as tool_executor.py
    participant SG as Approval + ContentGuard + LoopGuard
    participant LLM as Model Endpoint (Local / Cloud)
    participant DB as state.db + verification_evidence.db

    User->>UI: Send prompt
    UI->>GW: WebSocket prompt event
    GW->>GW: Resolve toolsets, disabled_toolsets, supports_vision
    GW->>AG: _make_agent() with live tools & reasoning_config
    AG->>LLM: chat.completions (model, temp, reasoning_effort, tools)
    LLM-->>AG: tool_calls (e.g. terminal / read_file / patch)
    AG->>EX: Dispatch tool call
    EX->>SG: pre_tool_call hooks + approval + guardrails
    alt Allowed (or Turbo Mode)
        SG-->>EX: allow (Turbo logs security.turbo_bypass)
        EX->>EX: Execute tool & truncate output (tool_output_limits)
        EX->>DB: Record tool result + file-mutation evidence
    else Denied / Blocked
        SG-->>EX: BLOCKED message
        EX->>SG: record_blocked_call() (warn at 1, halt at 2)
    end
    EX-->>AG: tool result message
    AG->>LLM: Continue turn (or halt immediately on guardrail)
    LLM-->>AG: Final assistant response
    AG->>DB: Persist session, messages, usage, cache tokens
    GW-->>UI: Stream tokens + completion event
```

## 3. Core Architectural Invariants

1. **Loopback-first networking**: Backend HTTP (`127.0.0.1:<ephemeral>`), local runtime, and local `llama-server.exe` (`127.0.0.1:8100`) bind to loopback by default.
2. **Dynamic toolset resolution**: On every new `dashboard` session, `tui_gateway/server.py` preserves configured platform toolsets (`terminal`, `file`, `code_execution`, etc.), omits `vision` when `supports_vision: false`, and only injects `browser_guidance` when `browser` is not in `agent.disabled_toolsets`.
3. **Model-scoped temperature & reasoning**: `agent/chat_completion_helpers.py` resolves per-model `temperature` from `providers.<p>.models.<m>.temperature` before `model.temperature`, so local small models can run at `0.2` without altering cloud model defaults. `agent/reasoning_params.py` keeps reasoning `extra_body` default-False unless explicitly supported.
4. **Loop guardrail coverage for blocked calls**: `agent/tool_executor.py` routes plugin/approval denials through `ToolCallGuardrailController.record_blocked_call(...)`, warning on the 1st block and hard-stopping on the 2nd block (even if arguments are rephrased) while keeping file-mutation verification untouched.
5. **Hot-reloadable runtime limits**: `hermes_cli/config.py` and `tools/tool_output_limits.py` both invalidate caches on `(path, mtime_ns, size)`, and `tools/approval.py` reads `nexus_policy.json` on every gate check.

## 4. SQLite Persistence Map

| Database / File | Location | Purpose |
|---|---|---|
| `state.db` | `data/indra-auto-home/state.db` | Sessions, messages, FTS indexes, `session_model_usage`, `nexus_schedules`, `nexus_runs`, `nexus_approvals`, `nexus_telemetry`, `failure_museum` |
| `verification_evidence.db` | `data/indra-auto-home/verification_evidence.db` | `verification_state` tracking edited file paths and timestamps per session |
| `events.sqlite3` | `data/indra-auto-home/provenance/events.sqlite3` | Ed25519-signed SHA-256 hash-chained audit log |
| `content-guard.sqlite3` | `data/indra-auto-home/workspace-data/content-guard.sqlite3` | Per-(session, turn) untrusted-content exposure ledger |
| `peers.sqlite3` | `data/indra-auto-home/workspace-data/peers.sqlite3` | Connected Indra peer identities, invites, and tier grants |
| `knowledge/*` | `data/indra-auto-home/workspace-data/knowledge/` | Local RAG index, binary-quantized embeddings, quarantine table, and ACL rules |
| `nexus_policy.json` | `data/indra-auto-home/nexus_policy.json` | Active `permission_mode` (`ask`, `allow_for_me_session`, `allow_for_me_always`, `turbo`, `deny`) and per-tool grants |
