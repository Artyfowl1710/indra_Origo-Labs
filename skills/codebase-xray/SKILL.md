---
name: codebase-xray
description: Generate a compact repo map of tree, manifests, entrypoints, and test runners without context bloat.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Codebase X-Ray

Map an unfamiliar repository cheaply before reading large files.

## Workflow
1. Run:
   `python <skill_dir>/scripts/repo_map.py . --max-depth 3 --max-entries 120`
2. Read the returned JSON:
   - `manifests`: dependency/config files (`pyproject.toml`, `package.json`, etc.)
   - `entrypoints`: likely main files to inspect first
   - `test_runners`: detected test commands
   - `tree`: filtered file list (skips `node_modules`, `.git`, `.venv`, `dist`, `build`)
3. Read only the 1-3 relevant files using `read_file` with targeted `offset`/`limit`.
4. If the user asked for a saved architecture map, write it to `outputs/repo_map.json` or `outputs/repo_map.md` and confirm it exists.

## Guardrails
- Never dump whole repos with `Get-ChildItem -Recurse` or `find .`.
- Lower `--max-depth 2` for huge monorepos.
