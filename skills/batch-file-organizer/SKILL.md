---
name: batch-file-organizer
description: Safe dry-run-first batch rename, extension sorting, and SHA-256 duplicate finder inside a target folder.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Batch File Organizer

Organize cluttered folders safely with mandatory dry-run preview.

## Workflow
1. Always run a **dry-run** stdlib Python script first showing every planned move/rename and duplicate SHA-256 group:
   - Sort rule: map extensions to folders (`docs`, `images`, `data`, `code`, `archives`, `other`).
   - Duplicate check: group files by exact `(size, sha256)` hash; keep the first path, report extras.
2. Save the dry-run plan to `outputs/organize_plan.json` and summarize counts to the user.
3. Only apply moves/renames after explicit confirmation (or when the user directly requested execution), skipping collisions by appending `_1`, `_2`.
4. Never delete duplicates automatically; move candidates to `_duplicates_review/` or report paths.

## Guardrails
- Never touch `.git`, `node_modules`, `.venv`, system folders, or files outside the target directory.
- Verify `exit_code == 0` and final counts match the plan.
