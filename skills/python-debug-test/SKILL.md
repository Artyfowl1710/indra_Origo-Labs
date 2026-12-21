---
name: python-debug-test
description: Disciplined Python debugging: run tests first, make surgical patches, and require exit_code == 0.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Python Debug & Test

Debug Python failures with minimal edits and strict evidence.

## Workflow
1. Use relative paths from active `cwd` (never repeat the workspace folder name).
2. Run the smallest relevant test first via `terminal`:
   - `python -m unittest tests/test_target.py` (or `pytest -q tests/test_target.py` if installed)
3. Inspect the failing file and line slice with `read_file` (`offset` and `limit`).
4. Form one root-cause hypothesis. Apply a focused edit with `patch`.
5. Re-run the exact test command. If it still fails, inspect the new output before editing again.
6. Save any requested report or log inside `outputs/`.

## Guardrails
- Never modify test files unless the user explicitly asked.
- Never repeat the exact same failing command unchanged more than once.
- Never claim tests passed unless the last tool output shows `exit_code == 0` and passing counts.
- Prefer `.venv` / `uv run` over global `pip install`.
