---
name: fastapi-local-api
description: Build and launch a local JSON API with /health and CORS using FastAPI or stdlib fallback.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# FastAPI Local API

Build minimal local JSON APIs that run cleanly with FastAPI/uvicorn or stdlib fallback.

## Workflow
1. Copy or adapt `<skill_dir>/scripts/app_template.py` into `outputs/<api>/app.py` with `write_file`.
2. Add endpoints keeping `/health` returning `{"ok": true}` and CORS configured.
3. Syntax-check: `python -m py_compile outputs/<api>/app.py`.
4. Launch detached (never block `terminal`):
   - PowerShell: `Start-Process python -ArgumentList "outputs/<api>/app.py --port 8000" -WindowStyle Hidden -PassThru`
   - Linux: `nohup python3 outputs/<api>/app.py --port 8000 >/tmp/api.log 2>&1 &`
5. Verify `/health` returns `200`:
   - PowerShell: `Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/health | Select StatusCode,Content`
   - Linux: `curl -sS http://127.0.0.1:8000/health`
6. Run `uv run --with fastapi --with uvicorn outputs/<api>/app.py` only if FastAPI features are required and not installed.

## Guardrails
- Save project files inside `outputs/<api>/`.
- Verify `exit_code == 0`, file existence, and HTTP `200` before reporting completion.
