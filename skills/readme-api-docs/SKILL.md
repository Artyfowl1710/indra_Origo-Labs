---
name: readme-api-docs
description: Generate verified README and API endpoint docs matching real code, commands, and directory layout.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# README & API Docs

Write accurate documentation grounded strictly in real code.

## Workflow
1. Run `codebase-xray` (`repo_map.py`) to capture exact directory tree, manifests, and entrypoints.
2. Inspect route definitions and CLI flags using `search_files` (e.g. `@router.`, `@app.`, `argparse`).
3. Write `outputs/README.md` (or repo `README.md` only if asked) with:
   - Purpose in 2 sentences
   - Quickstart commands copied verbatim from verified runs
   - Compact directory tree
   - API table (`Method | Path | Purpose`) matching actual handlers
   - Configuration / env var names (never secret values)
4. Verify referenced file paths actually exist on disk.

## Guardrails
- Never document hypothetical flags, endpoints, or features not present in code.
- Plain ASCII punctuation only.
- Confirm file exists on disk before reporting done.
