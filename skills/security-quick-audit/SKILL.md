---
name: security-quick-audit
description: Scan code for hardcoded secrets, private keys, eval/exec, shell=True, pickle, and SQL interpolation.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Security Quick Audit

Run a fast, redaction-safe static scan before shipping code.

## Workflow
1. Run:
   `python <skill_dir>/scripts/secret_scan.py <target_dir>`
2. Review findings grouped by `rule`:
   - `secret_key` / `private_key`: move to env vars immediately; rotate if real.
   - `unsafe_eval_exec`: replace with `ast.literal_eval` or explicit dispatch.
   - `unsafe_shell_true`: pass argv list with `shell=False`.
   - `unsafe_pickle`: replace with JSON for untrusted input.
   - `sql_interpolation`: use parameterized `?` / `%s` queries.
3. Confirm each hit is real (skip obvious tests/docs) before patching.
4. Save formal reports to `outputs/security_audit.json` or `outputs/security_audit.md` and verify disk existence.

## Guardrails
- Never echo raw secret values in chat or logs (`secret_scan.py` already redacts matches).
- Re-run the scan after fixes and confirm `exit_code == 0`.
