# Nexus & Proof System

**Nexus & Proof** connects local context safely to local or cloud reasoning, verifies outputs independently, records lessons into the Failure Museum, and issues tamper-evident SHA-256 Proof Cards.

## 1. Execution Pipeline (Steps A-F)

```mermaid
sequenceDiagram
    participant UI as NexusPage.tsx
    participant API as web_routers/nexus.py
    participant SCH as agent/nexus_scheduler.py
    participant RAG as origo_runtime/rag_acl.py
    participant FM as agent/failure_museum.py
    participant LLM as Builder (Local or Cloud)
    participant SK as Skeptic Verifier
    participant EV as auto_evidence.py + state.db

    UI->>API: POST /api/nexus/schedules/{job_id}/run-now
    API->>API: resolve_nexus_target (config.yaml -> env)
    API->>SCH: run_schedule_now()
    SCH->>RAG: Step A - gather RBAC-safe context (strip EWV/denied)
    SCH->>FM: Step B - recall top 3 lessons (<= 300 tokens)
    SCH->>LLM: Step C - Builder pass
    LLM-->>SCH: summary + proposed_changes + telemetry
    SCH->>SK: Step D - Skeptic verify (max 1 bounded auto-fix retry)
    SK-->>SCH: VERIFIED | NEEDS_FIX | ABSTAIN
    SCH->>EV: Step E - write EVIDENCE.md + SHA-256 Proof Card
    SCH->>EV: Step F - persist nexus_runs + optional Telegram / 1-tap approval
    API-->>UI: Proof Card + execution_mode (Live Run or Offline Demo)
```

## 2. Dynamic Provider & Model Resolution (`agent/fireworks_nexus.py`)

Resolution follows a strict no-hardcoding policy:

1. **`auto`** (recommended default for schedules): Follows your active `config.yaml` `model.provider`, `model.base_url`, and `model.default`. Currently this routes directly to your active local model or configured free router.
2. **`local`**: Resolves to your configured local loopback endpoint (`127.0.0.1`, `localhost`, or `::1`). Loopback endpoints take precedence over any global `OPENAI_BASE_URL` env var and require no API key.
3. **`freeai` / `requesty` / `openrouter` / `fireworks`**: Reads provider `base_url`, `key_env` (from `config.yaml` or `.env`), and configured model. No paid slug is ever hardcoded when a model override is empty.
4. **Offline Demo (`?mock=true`)**: Only runs when explicitly clicked or when a non-loopback target is missing an API key or model. Demo rows carry `is_mock = 1` and are strictly excluded from live speed and savings KPI cards.

## 3. Data Sources Behind the Nexus & Proof Tab

| Panel | Source | Mock Excluded? |
|---|---|---|
| **Nexus Speed** | `state.db` `nexus_telemetry` (`status='ok'` vs errors) + chat cache-hit fallback | Yes (`is_mock = 0`) |
| **Savings vs Frontier** | `state.db` `nexus_telemetry` + `nexus_runs` | Yes (`is_mock = 0`) |
| **Live Session & File Evidence** | `state.db` `sessions` + `verification_evidence.db` `verification_state` | Live only |
| **Observed Benchmarks** | `outputs/OFFICIAL_TBENCH_RESULTS.json` & `outputs/SOTA_RAG_BENCHMARK.json` (plus optional snapshot files when present) | Labeled by snapshot |
| **Recent Nexus Runs** | `state.db` `nexus_runs` | Labeled `DEMO` when `is_mock = 1` |
| **Shareable Proof Card** | Latest live `nexus_runs` card -> else latest `verification_evidence.db` receipt -> else latest run | Clearly labeled |
| **Living Failure Museum** | `state.db` `failure_museum` | Live incidents |

## 4. API Reference (`hermes_cli/web_routers/nexus.py`)

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/nexus/telemetry` | Live KPIs, `ok_calls`, `error_calls`, `live_sessions_summary`, `evidence_records`, `benchmark_summary`, `config_summary` |
| `GET` | `/api/nexus/schedules` | Saved schedules, `recent_runs`, and `evidence_records` |
| `POST` | `/api/nexus/schedules` | Create or update a scheduled job (upserted by deterministic name hash or `job_id`) |
| `POST` | `/api/nexus/schedules/{job_id}/run-now` | Trigger immediately (`?mock=true` for Offline Demo) |
| `GET` | `/api/nexus/approvals` | List pending/decided 1-tap approvals |
| `POST` | `/api/nexus/approvals/{approval_id}` | Approve or reject a pending Nexus action |
| `GET` | `/api/failure-museum` | Recall captured lessons and prevention counts |
| `POST` | `/api/proof-card` | Retrieve or generate a SHA-256 Proof Card |
| `GET/POST/DELETE` | `/api/rag/acl` | Manage Org RBAC prefix rules |
| `GET/POST` | `/api/nexus/policy` | Read or update `permission_mode` (`ask`, `allow_for_me_session`, `allow_for_me_always`, `turbo`, `deny`) |
