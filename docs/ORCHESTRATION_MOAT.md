# Orchestration Moat — Phase 3 Runbook

How a job delegated from **Slack / Telegram / Desktop** fans out to parallel
workers, gets verified, and returns proof — using only pieces already in
this repo. Status: **built + smoke-tested 2026-12-12** (see §5). Telegram/
Slack *ingress* depends on gateway venv deps (§4) — everything downstream
of ingress (fan-out, verify, evidence, cost receipt) works today.

## 1. Architecture (ingress → proof)

```
Telegram/Slack/Desktop msg
  → gateway platform adapter (plugins/platforms/{telegram,slack}/adapter.py)
  → Agent.run(allow_parallel=True)            app/agent.py:271 (desktop)
                                              hermes run_agent (gateway)
  → parallel_tasks / task_graph               app/agent.py _run_parallel_tasks
                                              delegate_task (hermes live runtime)
  → read-only child workers (own budgets,
    no writes/plugins/recursion)              safe_tools allowlist
  → synthesis (parent model)
  → Auto-Evidence Engine                      agent/auto_evidence.py (Phase 1)
  → delivery back to originating chat         gateway/delivery.py
```

Cron variant: `cronjob_manage` schedules a self-contained prompt (+optional
skills/script/monitor); runs in a fresh session; final response delivered to
`deliver` target (origin / all / bot-chat / platform:chat:thread). Failures
go to `failure_deliver` (use `local` to suppress noise in shared channels).

## 2. Delegate from chat (operator steps)

1. **Telegram:** message your bot (after §4 fix). **Slack:** DM/`@mention`
   the app in an allowed channel (Socket Mode). **Desktop:** open a chat,
   paste the job.
2. Phrase independent subtasks explicitly ("research A, B, C in parallel") —
   the harness fans out *only* independent read-only work (max 3 via
   `parallel_tasks`, max 6-node DAG via `task_graph`; hermes `delegate_task`
   allows up to 10).
3. Parent synthesizes, runs Auto-Evidence, replies in-thread with:
   verified `EVIDENCE.md` bundle + cost receipt (tokens × provider).

## 3. Cost receipt format

From `session_model_usage` (state.db): model, billing_provider,
input/output tokens, est. cost, api calls — e.g. this build's totals:
$1.23 recorded (custom $1.15 + gemini $0.08; openrouter rows $0 free tier).

## 4. Telegram/Slack diagnosis (2026-12-12) — exact blockers

`gateway_state.json`: telegram `fatal/adapter_unavailable`, discord same,
whatsapp `disconnected/needs_attention`. Slack: **not in `platforms:` config
at all** (only a toolset name) → never attempted.

Root cause chain (verified):
1. `config.yaml` `platforms.telegram.enabled: true`; `.env` HAS
   `TELEGRAM_BOT_TOKEN` + `TELEGRAM_ALLOWED_USERS` (present, redacted).
2. `_create_adapter()` returns None → `gateway/run_startup.py` marks
   `adapter_unavailable`. Adapter factory requires
   `plugins/platforms/telegram/adapter.py` which gates on
   `from telegram import ...` (`TELEGRAM_AVAILABLE`, l.116-127).
3. **Live venv import test: `telegram` MISSING, `slack_sdk` MISSING**
   (`aiohttp` OK). Declared in `pyproject.toml` extras:
   `messaging = [python-telegram-bot[webhooks]==22.8, slack-bolt==1.30.0,
   slack-sdk==3.43.0, ...]` — extras were never installed into the gateway venv.

**Fix (Mihir-approved 2026-12-12):**
```
# in hermes-agent venv (the one running hermes_cli.main gateway run)
pip install "python-telegram-bot[webhooks]==22.8" "slack-bolt==1.30.0" "slack-sdk==3.43.0"
# Slack also needs SLACK_BOT_TOKEN (xoxb-...) + SLACK_APP_TOKEN (xapp-..., connections:write)
# + config.yaml: platforms.slack.enabled: true
# then restart gateway; verify gateway_state.json telegram.state != fatal
```
Discord shares the same root cause (`discord.py` in same extra).

## 5. Smoke test (2026-12-12)

3 parallel read-only research subtasks via `delegate_task` (delegation
`deleg_a398ef13`): (A) workspace `docs/INDEX.md`, (B) architecture plan
Phase 1, (C) `app/harness.py` budgets. Result: **PARTIAL 1/3** — A completed
(97.9s); B/C stopped at ~0.7s by local outbound policy (see
`outputs/indrahq-architecture/phase3-smoke/EVIDENCE.md`).

## 6. Safety properties inherited (not new promises)

- Children are read-only: no write proposals, plugins, sandbox, or recursion.
- Parent run caps delegated children (`INDRA_MAX_CHILD_TASKS_PER_RUN`, global
  child slots); every child has its own time/step/tool budget.
- Web/plugin/sandbox actions still require per-action approval; secrets are
  redacted before reaching the model.
- Auto-Evidence never blocks completion; screenshot is opt-in.
