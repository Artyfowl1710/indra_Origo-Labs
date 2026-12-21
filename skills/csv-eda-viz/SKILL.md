---
name: csv-eda-viz
description: Profile a CSV (rows, cols, nulls, types, stats) and save JSON/Markdown summary plus PNG or SVG/HTML charts.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# CSV EDA & Viz

Generate instant descriptive stats and visual charts from any local CSV.

## Workflow
1. Verify the CSV path exists using `Test-Path` / `test -f` or `read_file` (first 5 lines).
2. Run:
   `python <skill_dir>/scripts/eda_csv.py <path/to/data.csv> --out-dir outputs`
3. Read the JSON stdout confirming `"ok": true` and listing created files:
   - `outputs/eda_summary.json`
   - `outputs/eda_summary.md`
   - `outputs/eda_charts.html` (standalone SVG fallback, zero install)
   - `outputs/eda_chart.png` (created automatically if `matplotlib` is installed)
4. Read `outputs/eda_summary.md` and highlight top anomalies, missing values, and skew.
5. Verify every reported file exists on disk before replying.

## Guardrails
- Always save outputs under `outputs/`.
- For PNG charts when `matplotlib` is absent, use `uv run --with matplotlib` only if the user explicitly asks for PNG.
