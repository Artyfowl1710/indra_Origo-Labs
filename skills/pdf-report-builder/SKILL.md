---
name: pdf-report-builder
description: Create clean paginated PDF reports saved to outputs/ using installed libs or print-ready HTML/CSS.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# PDF Report Builder

Build paginated PDF reports in `outputs/<name>.pdf`.

## Workflow
1. Check available generator:
   - Preferred if installed: `reportlab` or `weasyprint` via `python -c "import reportlab"`.
   - Zero-install fallback: write clean semantic HTML with `@page { size: A4; margin: 18mm; }` print CSS to `outputs/<name>.html`, then print to PDF via headless Edge/Chrome if available (`msedge --headless --print-to-pdf=outputs/<name>.pdf outputs/<name>.html`).
   - Optional: `uv run --with reportlab python outputs/build_pdf.py`.
2. Structure: title banner, executive summary, section headings, clean tables, and page numbers.
3. Verify `exit_code == 0`, file exists, and size > 1 KB. If `pypdf` is available, check `len(PdfReader(path).pages)`.

## Guardrails
- Save final `.pdf` (and HTML source if used) under `outputs/`.
- Never claim a PDF was created unless `Path.is_file()` and non-zero size are confirmed.
