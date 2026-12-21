---
name: docx-formal-doc
description: Build styled Word (.docx) documents with clean headings, margins, and formatted tables saved to outputs/.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# DOCX Formal Doc

Generate crisp, styled `.docx` files saved to `outputs/<name>.docx`.

## Workflow
1. Use `python-docx` if installed, else `uv run --with python-docx python outputs/build_docx.py`.
2. Set 0.8-inch margins on `doc.sections[0]`.
3. Use proper heading hierarchy (`add_heading(..., level=0/1/2)`), concise paragraphs, and bullet lists.
4. For tables, apply `Table Grid` style, bold header row with shading (`#0B1220` fill / white text or `#E2E8F0` fill), and clean cell padding.
5. Save directly to `outputs/<name>.docx`.
6. Re-open with `Document("outputs/<name>.docx")` to verify paragraph and table counts plus non-zero file size.

## Guardrails
- Always save final `.docx` inside `outputs/`.
- Verify `exit_code == 0` and reload check before claiming the document is complete.
