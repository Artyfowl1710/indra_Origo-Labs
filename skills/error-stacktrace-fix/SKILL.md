---
name: error-stacktrace-fix
description: Extract failing file and line from tracebacks, read a tight slice, patch one root cause, and re-run.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Error Stacktrace Fix

Resolve runtime exceptions in minimal turns.

## Workflow
1. From the traceback, locate the deepest frame inside the user's repo (ignore stdlib/site-packages frames).
2. Read only +/-30 lines around that line using `read_file` (`offset`, `limit`).
3. Classify the failure before editing:
   - `KeyError` / `AttributeError`: missing key or `None` guard.
   - `TypeError`: wrong arg count, type mismatch, or unexpected `None`.
   - `FileNotFoundError`: relative vs `cwd` path error.
   - `ImportError`: wrong Python/venv or missing dependency.
   - `UnicodeDecodeError`: pass `encoding="utf-8"`.
4. Form one hypothesis and apply one surgical `patch`.
5. Re-run the failing command once and verify `exit_code == 0`.

## Guardrails
- Do not wrap broken code in broad `try/except: pass`.
- Do not read entire 1,000-line files when the traceback names one line.
- Report the exact root cause and verified output only after `exit_code == 0`.
