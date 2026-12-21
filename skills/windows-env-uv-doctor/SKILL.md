---
name: windows-env-uv-doctor
description: Fast stdlib diagnostic checking Python path/version, uv, node, git, GPU memory, and busy dev ports.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Windows Env & uv Doctor

Diagnose local dev environment issues in one call.

## Workflow
1. Run:
   `python <skill_dir>/scripts/env_check.py`
2. Inspect the JSON output:
   - `python.executable`: confirm you are not hitting the Microsoft Store `python3` stub.
   - `tools.uv` / `node` / `npm` / `git`: verify paths and versions.
   - `gpu`: VRAM total and used via `nvidia-smi` (if present).
   - `busy_ports`: flags occupied ports among `3000, 5173, 8000, 8080, 8100`.
3. Fix findings cleanly:
   - Prefer `uv run --with pkg script.py` over global `pip install`.
   - Pick an unused port or inspect owner via `Get-NetTCPConnection -LocalPort <port>`.
4. Save snapshot to `outputs/env_report.json` only if requested.

## Guardrails
- Read-only diagnostic; do not kill running processes unless the user asks.
