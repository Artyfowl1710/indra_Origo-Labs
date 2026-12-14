# Changelog — Harness Phases 1–4C (2026-12-12)

Branch: `feat/harness-phases-1-4c` off `origin/main` (includes merged PRs #18/#19).
Tests: **60/60 targeted OK (1 skipped)** — `tests.test_phase{1_reliability,2_self_upgrade,4a,4c_rag_acl}` + harness/tools/evidence.

## Phase 1 — Reliability & Auto-Evidence
- `agent/tool_reliability.py` (+ `app/` mirror): payload validation with schema-diff errors, chunking hints, per-session circuit breaker (2 identical failures).
- Wired into `model_tools.py` dispatch + `app/agent.py` loop; `tools/file_tools.py` chunk hint; `tools/skill_manager_tool.py` exact over-by counts.
- `app/tools.py`: richer validator errors; opt-in `seed_workspace_docs()`.
- `agent/auto_evidence.py` (+ `app/`): verified EVIDENCE.md (hashes, exit codes, latency split, cost).

## Phase 2 — Guarded Self-Optimizing Loop (propose-only)
- `agent/self_upgrade/{telemetry,propose,bench,gate}.py`: state.db friction telemetry, one-proposal generation, bench gate (+10% / ≤5%), HITL gate + snapshot rollback. Default `propose` — zero auto-writes to core/config.
- `agent/curator.py`: `get_consolidate_mode()` → `propose|off`, diff-approved only.
- Live bench verdicts: Qwen3.5-4B thinking, hermes-3-llama-8b, qwen2.5-coder:14b all `keep=False` — proposal `b721f1028159` stays propose-only.

## Phase 3 — Orchestration Moat
- Outbound-policy false-positive fix in `hermes_cli/plugins_dispatch.py` (snapshot-first; verified 6/6 concurrent in gateway venv). Runbook: `docs/ORCHESTRATION_MOAT.md`.
- Telegram/Slack pins installed in gateway venv (`python-telegram-bot==22.8`, `slack-bolt==1.30.0`, `slack-sdk==3.43.0`); telegram `connected` post-restart.
- Tier-1 cleanup: 588.9 MB freed (`dist/` untouched).

## Phase 4A — Session continuity, non-thinking models, read guards
- `agent/session_sanitize.py` (+ `app/` mirror): provider-neutral strip of foreign reasoning on non-thinking targets AND switch/hydrate boundaries; orphan tool-call close/drop.
- Capability gate default-False in `agent/reasoning_params.py`; transport strip in `agent/transports/chat_completions.py`; `switch_model` boundary flag.
- `app/main.py:_hydrate_history()` — same-session resume from state.db after dashboard restart.
- `agent/file_safety.py`: trusted workspace prefixes (`app/`, the integrated agent/workbench, `tests/`, `docs/`) after credential denies (deny always wins).

## Phase 4C — Local Org RAG + RBAC + personal_temp
- `app/rag_acl.py`: path-prefix tiers (`read_allowed` / `execute_without_view` / `denied`), fail-closed default when rules exist, legacy read-all when none; `sanitize_session_id` traversal-proof.
- `app/rag.py`: ACL candidate gating before ranking (denied/other-session excluded), EWV column projection (no raw `c.text` in response), `personal_temp/<session_id>/` isolation in search + context.
- `app/main.py`: `GET/POST /api/rag/acl`, `session_id` on search/ask-context.

Safety: no secrets committed (`.env*`, `auth.json`, `*.pem`, `*token*`, `state.db`, `data/`, `.indra-python/`, `dist/` ignored + verified unstaged). Kaivalya's PR #18/#19 files untouched.
