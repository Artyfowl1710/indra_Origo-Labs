---
name: web-app-localhost
description: Serve a static web app from outputs/<app>/ on a free 127.0.0.1 port without blocking terminal.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Web App Localhost

Use the bundled helper to launch static apps in the background. Never run `python -m http.server` directly in the foreground because it hangs `terminal`.

## Workflow
1. Write HTML, CSS, and JS files to `outputs/<app>/` using `write_file` (start from `ui-design-tokens` CSS if helpful).
2. Confirm `outputs/<app>/index.html` exists via `read_file` or `Test-Path` / `test -f`.
3. Start the detached server:
   `python <skill_dir>/scripts/serve_local.py --dir outputs/<app>`
   Read the JSON output for `url`, `port`, `pid`, `status`, and `stop_cmd`.
4. Verify HTTP `200` and local asset paths using `browser-smoke-test` (`check_site.py <url>`).
5. Report the live `url` and exact `stop_cmd` to the user.

## Stop Server
`python <skill_dir>/scripts/serve_local.py --dir outputs/<app> --stop`

## Guardrails
- Bind strictly to `127.0.0.1`, never `0.0.0.0`.
- Save app files under `outputs/<app>/` (relative to `cwd`).
- Do not claim the server is running unless `serve_local.py` exited `0` with `"status": 200`.
