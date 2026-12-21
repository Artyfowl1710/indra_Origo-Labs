---
name: lab-assignment-runner
description: Organize college/lab submissions with runnable code, captured stdout, plots, and explanation in outputs/.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Lab Assignment Runner

Package clean, reproducible lab submissions inside `outputs/lab_<name>/`.

## Workflow
1. Create directory structure:
   - `outputs/lab_<name>/src/` (clean runnable code)
   - `outputs/lab_<name>/results/` (raw stdout log + CSV/JSON outputs + plots)
   - `outputs/lab_<name>/REPORT.md` (aim, approach, exact run command, observed output, conclusion)
2. Run the code via `terminal`, redirecting or saving actual stdout/stderr into `outputs/lab_<name>/results/run_log.txt`.
3. Verify `exit_code == 0` and confirm every plot/result file exists on disk.
4. Quote only real printed numbers in `REPORT.md`.

## Guardrails
- Never hand-type fake console output or made-up observations.
- Keep paths relative to `cwd` so instructors can re-run cleanly.
- Verify all listed submission files exist before reporting complete.
