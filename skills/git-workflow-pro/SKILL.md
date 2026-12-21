---
name: git-workflow-pro
description: Safe git status/diff triage, branch creation, conventional commits, PR notes, and conflict resolution.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Git Workflow Pro

Manage git cleanly without losing user work.

## Workflow
1. Inspect state first:
   `git status -s` and `git diff --stat`
2. Inspect exact changes only for relevant files: `git diff path/to/file`.
3. Create feature branch before editing when asked: `git switch -c feat/<short-name>`.
4. Stage explicitly (avoid blind `git add -A` on dirty trees): `git add file1 file2`.
5. Use conventional commit titles: `feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:`.
6. For merge conflicts: locate `<<<<<<<` with `search_files`, resolve both sides carefully, re-run tests, then stage.
7. Save PR summaries to `outputs/pr_summary.md` if requested.

## Guardrails
- Never run `git reset --hard`, `git push --force`, or delete branches without explicit user approval.
- Never commit `.env`, keys, or backup folders.
- Verify `exit_code == 0` after git operations.
