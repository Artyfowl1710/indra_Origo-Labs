# Security, Permissions & Turbo Mode

Indra Setu enforces defense-in-depth across tool execution, untrusted content exposure, RAG data access, peer collaboration, and runtime loop safety.

## 1. Permission Decision Flow

```mermaid
flowchart TD
    Call["Agent proposes tool call"] --> Floor{"Hardline / deny-rule floor?"}
    Floor -- "Yes (e.g. approvals.deny)" --> HardBlock["BLOCKED (non-interactive)"]
    Floor -- "No" --> Turbo{"nexus_policy.json == turbo?"}
    Turbo -- "Yes" --> AuditTurbo["Append security.turbo_bypass to AuditLog"]
    AuditTurbo --> Loop["tool_loop_guardrails (still active)"]
    Turbo -- "No" --> CG{"ContentGuard exposed turn & non-exempt?"}
    CG -- "Yes" --> Once["One-shot human review (require_human_once)"]
    CG -- "No" --> Gate{"approvals.mode / session / always grant"}
    Gate -- "Approved" --> Loop
    Gate -- "Needs confirmation" --> Prompt["User approval dialog"]
    Prompt -- "Approved" --> Loop
    Prompt -- "Denied / Timeout" --> Denied["BLOCKED -> record_blocked_call (warn 1, halt 2)"]
    HardBlock --> Denied
    Loop -- "OK" --> Exec["Execute tool + screen_result + AuditLog"]
```

## 2. Permission Modes (`nexus_policy.json`)

| Mode | `approvals.mode` Sync | Standard Prompts | `ContentGuard` `require_human_once` | Protected Files (`AGENTS.md`, etc.) | Plugin `approve` Hooks | `lazy_deps` TTY Prompt | Loop Guardrails & Audit |
|---|---|---|---|---|---|---|---|
| `ask` | `manual` | Ask | Ask | Ask | Ask | Ask | ON |
| `allow_for_me_session` | `smart` | Session YOLO | Ask for exempt tools / untrusted | Ask | Auto (unless `require_human_once`) | Ask | ON |
| `allow_for_me_always` | `smart` | Persistent YOLO | Ask for exempt tools / untrusted | Ask | Auto (unless `require_human_once`) | Ask | ON |
| `turbo` | `off` | **Bypassed** | **Bypassed** | **Bypassed** | **Bypassed** | **Bypassed** | **ON** |
| `deny` | `manual` | Blocks web/plugin rules | Ask | Ask | Blocks | Ask | ON |

**Immediate toggle-off**: `tools/approval.py`, `origo_runtime/content_guard.py`, `tools/file_tools_write_guards.py`, `hermes_cli/plugins.py`, and `tools/lazy_deps.py` read `nexus_policy.json` dynamically on every call (no frozen flag, no restart needed). Switching away from `turbo` restores every normal gate on the very next call.

## 3. Non-Interactive Safety Boundaries

Even in `turbo`, non-interactive hard-blocks that never show a permission prompt remain intact:
- Catastrophic hardline command blocks and explicit `approvals.deny` rules in `tools/approval.py`.
- Air-gap package policy (`security.allow_lazy_installs: false` and `security.dependency_policy.mode: offline`) in `tools/lazy_deps.py`.
- Outbound canary checks in `origo_runtime/canaries.py`.
- SQL-level Org RBAC exclusions in `origo_runtime/rag_acl.py`.

## 4. Org RBAC Tiers (`origo_runtime/rag_acl.py`)

Each path prefix in Knowledge Studio carries both a local agent tier and a peer tier:

- `read_allowed`: Indexed and returned normally (tagged `untrusted_evidence: true`).
- `execute_without_view`: Raw text is stripped locally; only citation metadata and SHA-256 hash leave the machine.
- `execute_only`: Excluded from RAG prose indexing (ideal for Python/script tools); callable only via controlled execution.
- `denied`: Excluded at SQL query time before scoring or prompt construction.

## 5. Tool Loop Guardrails (`agent/tool_guardrails.py`)

- `exact_failure_warn_after: 2` / `hard_stop_after.exact_failure: 4`
- `same_tool_failure_warn_after: 3` / `hard_stop_after.same_tool_failure: 6`
- `idempotent_no_progress: 2` warn / `4` block
- `hard_stop_after.blocked_tool: 2`: Repeated user-denied or timed-out calls to the same tool (even with rephrased arguments) warn on the 1st block and halt the turn on the 2nd block without entering the file-mutation verifier.

## 6. Ed25519 Signed Audit Chain (`origo_runtime/audit.py`)

Every sensitive event (`security.untrusted_context`, `security.turbo_bypass`, `security.permission_mode_changed`, `rag.acl_updated`, `chat.renamed`, etc.) is appended to `provenance/events.sqlite3` as a canonical JSON entry chained by previous SHA-256 digest and signed with an Ed25519 key. Verify integrity at any time with:

```powershell
.\.indra-python\Scripts\python.exe scripts\verify_audit_checkpoint.py
```
