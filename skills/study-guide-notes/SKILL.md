---
name: study-guide-notes
description: Turn lecture notes, PDFs, or slides into structured Markdown study guides, formulas, and revision tables in outputs/.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Study Guide Notes

Distill dense course material into high-retention Markdown notes.

## Workflow
1. Read source notes in slices with `read_file` (or extract PDF text via `pypdf` if needed).
2. Save structured guide to `outputs/<topic>_study_guide.md` containing:
   - **Core Concepts** (concise definitions, <= 2 lines each)
   - **Key Formulas / Rules** (plain formula + when to apply + units)
   - **Comparison Table** (for easily confused concepts)
   - **Common Exam Traps** (3-5 mistakes and corrections)
   - **5-Minute Revision Sheet** (compact checklist)
3. Verify the Markdown file exists on disk and is non-empty.

## Guardrails
- Stick strictly to source facts; label any extra intuition clearly as `[example]`.
- Keep formatting scannable with short bullets and tables.
- Save final file in `outputs/`.
