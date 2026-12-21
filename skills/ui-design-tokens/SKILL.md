---
name: ui-design-tokens
description: Drop-in dark and light CSS variables, typography scale, spacing, cards, and responsive grid tokens.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# UI Design Tokens

Give generated web apps crisp dark/light styling immediately using `<skill_dir>/assets/tokens.css`.

## Workflow
1. Load `<skill_dir>/assets/tokens.css` with `skill_view` (`file_path="assets/tokens.css"`).
2. Save it to `outputs/<app>/tokens.css` (or inline it in `<style>`) using `write_file`.
3. Link `<link rel="stylesheet" href="./tokens.css">` in `outputs/<app>/index.html`.
4. Build layouts with `.container`, `.grid`, `.card`, `.btn`, `.btn-primary`, `.muted`, and `.badge`.
5. Support light mode by toggling `data-theme="light"` on `<html>`.
6. Preview via `web-app-localhost` and check asset status with `browser-smoke-test`.

## Guardrails
- Keep contrast high: dark `--bg: #0b1220` with `--text: #f1f5f9`.
- Do not depend on external CDNs when offline reliability matters.
- Verify files exist in `outputs/<app>/` before reporting done.
