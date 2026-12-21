---
name: pptx-dark-deck
description: Generate high-contrast dark 16:9 PowerPoint (.pptx) decks in outputs/ preventing white-on-white slides.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# PPTX Dark Deck

Generate polished 16:9 dark PowerPoint decks with verified non-white backgrounds.

## Workflow
1. Write a JSON spec to `outputs/deck_spec.json`:
   ```json
   {
     "title": "Deck Title",
     "subtitle": "Concise subtitle",
     "slides": [
       {"kicker": "Section", "title": "Slide Title", "bullets": ["Point 1", "Point 2"]}
     ]
   }
   ```
2. Run (use `uv run --with python-pptx` if `python-pptx` is missing):
   `python <skill_dir>/scripts/deck_template.py --spec outputs/deck_spec.json --out outputs/<name>.pptx`
3. Check the JSON stdout:
   - `"ok": true`
   - `slides`: expected slide count
   - `bytes`: > 10,000
   - `bg_rgb`: every entry equals `"0B1220"` (solid dark fill, never default white)
4. Keep max 5 short bullets per slide for clean readability.

## Guardrails
- Always call `slide.background.fill.solid()` with dark RGB when extending the script.
- Save final `.pptx` inside `outputs/`.
- Never report completion unless `exit_code == 0` and file existence is verified.
