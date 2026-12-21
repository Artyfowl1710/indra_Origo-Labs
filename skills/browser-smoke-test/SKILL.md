---
name: browser-smoke-test
description: Verify localhost HTML pages return HTTP 200 with zero broken local script, stylesheet, or image links.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Browser Smoke Test

Verify a running localhost page and its local assets without heavy browser startup.

## Workflow
1. Ensure the target server is running (use `web-app-localhost` if needed).
2. Run:
   `python <skill_dir>/scripts/check_site.py http://127.0.0.1:<port>/`
3. Inspect the JSON output:
   - `status`: must be `200`
   - `has_title`: should be `true`
   - `assets_checked`: every local `<script>`, `<link>`, and `<img>` must be `200`
   - `issues`: fix every reported 404 or mismatched tag
4. Re-run until `exit_code == 0` and `"ok": true`.
5. Save a test log in `outputs/smoke_test.json` if requested.

## Guardrails
- Do not skip broken local asset paths; patch the HTML/filename and re-test.
- Never claim a site passed unless `check_site.py` exited `0` with `"ok": true`.
