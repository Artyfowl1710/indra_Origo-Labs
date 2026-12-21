---
name: resume-ats-tailor
description: Tailor a resume to a target job description using strictly verified user facts with zero fabrication.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Resume ATS Tailor

Align a user's resume to a job description without inventing anything.

## Workflow
1. Read the user's base resume and target JD carefully.
2. Extract top JD keywords: required skills, tools, domain terms, and verbs.
3. Map each keyword ONLY to existing facts in the user's resume (mark gaps explicitly as `Missing` - never fabricate!).
4. Rewrite bullets in `ACTION + TOOL/SKILL + VERIFIED IMPACT` format preserving exact dates, titles, companies, degrees, and numbers.
5. Save clean Markdown (and `.docx` via `docx-formal-doc` if requested) to `outputs/resume_tailored.md`.
6. Also save a short `outputs/resume_gap_report.md` listing matched vs missing JD keywords.
7. Verify output files exist on disk before replying.

## Guardrails
- ZERO fabricated metrics, employers, skills, or certifications.
- Single-column ATS-friendly layout (no nested tables or graphics).
