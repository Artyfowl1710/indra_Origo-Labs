---
name: xlsx-workbook-pro
description: Build formatted .xlsx workbooks in outputs/ with real Excel formulas, styled headers, and auto-fit widths.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# XLSX Workbook Pro

Create clean, formula-driven Excel workbooks saved to `outputs/<name>.xlsx`.

## Workflow
1. Use `openpyxl` directly if available, else `uv run --with openpyxl python outputs/build_xlsx.py`.
2. Write a short generator script in `outputs/build_xlsx.py` (or scratch) that:
   - Adds a bold styled header row (`PatternFill`, white bold font, frozen top row `ws.freeze_panes = "A2"`).
   - Writes real Excel formulas (`=SUM(B2:B10)`, `=AVERAGE(...)`), never hardcoded totals.
   - Applies number formats (`#,##0`, `$#,##0.00`, `0.0%`).
   - Auto-fits column widths (`max_len + 3`, capped at `45`).
   - Saves to `outputs/<name>.xlsx`.
3. Run the script and verify `exit_code == 0`.
4. Reload the saved workbook with `openpyxl.load_workbook("outputs/<name>.xlsx")` to confirm sheet names, row counts, and non-zero file size.

## Guardrails
- Always save final `.xlsx` inside `outputs/`.
- Never claim a workbook is ready until reload verification passes with `exit_code == 0`.
