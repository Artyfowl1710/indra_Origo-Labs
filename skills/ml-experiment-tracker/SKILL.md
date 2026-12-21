---
name: ml-experiment-tracker
description: Run reproducible ML train/eval experiments with fixed seeds, JSON metrics logs, and comparison tables in outputs/.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# ML Experiment Tracker

Keep ML experiments reproducible, comparable, and honest.

## Workflow
1. Fix random seeds (`random`, `numpy`, framework seed) at script start.
2. Separate train/val/test splits cleanly; never fit scalers or vectorizers on test data.
3. Log every run as a JSON record appended to `outputs/experiments.jsonl`:
   `{"run": "baseline", "seed": 42, "model": "...", "params": {...}, "metrics": {"val_score": 0.0}, "duration_s": 0.0}`
4. Compare all runs in `outputs/experiment_summary.md` showing exact delta vs baseline.
5. Verify script exits `0` and check `outputs/experiments.jsonl` exists on disk before reporting metrics.

## Guardrails
- Report exact printed numbers only; never invent accuracy or F1 scores.
- Keep dataset paths relative to `cwd`.
- Use `.venv` or `uv run --with scikit-learn` instead of global `pip install`.
