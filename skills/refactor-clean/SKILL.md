---
name: refactor-clean
description: Refactor code safely via small extractions, dead-code removal, type hints, and before/after tests.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Refactor Clean

Improve structure without changing observable behavior.

## Workflow
1. Baseline: run existing tests first via `terminal` and note passing count.
2. Read only the target function/module with `read_file` (`offset`/`limit`).
3. Apply one cohesive change per `patch`:
   - Extract repeated blocks into small named helpers.
   - Remove unused imports, dead branches, and duplicate constants.
   - Add concise type hints where clear.
   - Preserve public signatures and return shapes.
4. Re-run the exact same test command after each edit batch.
5. Check diff scope (`git diff --stat` if git exists).
6. Write any requested summary to `outputs/refactor_summary.md` and verify it exists.

## Guardrails
- Do not mix behavioral fixes with structural refactors.
- Stop and revert if tests regress and cannot be fixed cleanly in 1-2 patches.
- Require `exit_code == 0` on the final test run before reporting done.
