# Repository guidance for coding agents

- Product name: Indra Setu by Origo Labs. Keep this identity consistent in user-visible UI, docs and scripts.
- Windows-first and local-first. No network service should bind beyond loopback by default.
- Preserve the default-deny / approval-first safety model. Never add host-shell fallback to Docker execution.
- Keep optional integrations optional and report unavailable services clearly.
- Run `python -m compileall -q origo_runtime scripts tests`, `python -m unittest discover -s tests -v`, and `node --test origo-desktop/*.test.cjs` after changes.
- Add tests for every new API contract, especially path traversal, missing dependencies, invalid JSON, permission failure, output limits and concurrency.
- Avoid secrets and user runtime state in project archives: do not commit `.env`, `data/*.sqlite3`, logs, artifacts, workspace files, `.venv`, caches or model weights.
- Scientific claims must be sourced; synthetic scores are product smoke tests, not research evidence.
