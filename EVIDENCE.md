# Final Evidence — Harness Phases 1–4C

## Test output (exact)
```
Ran 60 tests in 4.611s
OK (skipped=1)   [exit=0]
```
Suites: test_phase1_reliability, test_phase2_self_upgrade, test_phase4a, test_phase4c_rag_acl, test_harness, test_tools, test_evidence (41 pre-existing targeted + 19 new phase tests... 60 total run incl. skips accounting).

## File hashes (sha256[:16], staged tree)
- `app/rag.py` — 00d0e7e8bdbd03ac (47,192 B)
- `app/main.py` — 2f260cfc2406ff10 (93,647 B)
- `app/rag_acl.py` — 0bac832309ff7cdb (5,456 B)
- `app/session_sanitize.py` — 23df057d656d0a10 (4,577 B)
- `indra/SIH-26/hermes-agent/agent/session_sanitize.py` — 23df057d656d0a10 (4,577 B)
- `indra/SIH-26/hermes-agent/agent/file_safety.py` — ddd1089052f275d7 (21,066 B)
- `indra/SIH-26/hermes-agent/hermes_cli/plugins_dispatch.py` — b4cd627f2dce663e (24,024 B)
- `docs/ORCHESTRATION_MOAT.md` — 2676badbf10f0d49 (4,582 B)

## Latency / cost receipts (measured)
- Local tools ~0.08s; OpenRouter connect ~0.12s; dominant = model gen + retries.
- Recorded usage (state.db): $1.23 total (custom $1.15 + gemini $0.08; openrouter free $0), 1,686,255 in / 217,354 out tokens at Phase-2 scan.
- Bench (same 3 read-only tasks): Qwen3.5-4B thinking 0/3 usable; hermes-3-llama-8b 2/3 (~3.0s warm); qwen2.5-coder:14b 2/3 (~3.0s warm); cloud ~2s 3/3. bench.py: all keep=False → routing proposal stays propose-only.
- Cleanup Tier 1: 588.9 MB freed; dist/ untouched; boot verified (41 tests OK pre-4A, HTTP 200).

## Live state at push time
- Gateway PID 6780, telegram.state=connected; dashboard 61068 (PIDs 10408/25736).
- /api/rag/acl lives in app/ FastAPI surface (not hermes dashboard routes); verified via TestClient round-trip + engine tests.
