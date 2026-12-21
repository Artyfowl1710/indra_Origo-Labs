---
name: cli-win-linux-cheatsheet
description: Cross-OS lookup translating Windows PowerShell, CMD, and Linux Bash commands and avoiding common shell traps.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# CLI Win/Linux Cheatsheet

Trap: PowerShell 5.1 lacks `sed -i`, `head`, `tail`, `wc`, `grep`, `cat -n`, `&&`, and `2>/dev/null` (use `;` and `2>$null`; PS 7+ has `&&`).

| Task | PowerShell / CMD | Linux Bash |
|---|---|---|
| List | `Get-ChildItem -Name`; `-Recurse -Depth 2`; CMD `dir /b` | `ls -la`; `find . -maxdepth 2` |
| Slice | `Get-Content f -TotalCount 50`; `Select-Object -Skip 9 -First 20` | `head -n 50 f`; `sed -n '10,29p' f` |
| Search | `Select-String -Path src\*.py -Pattern "foo"` | `rg -n "foo" src/` |
| File ops | `Test-Path f`; `New-Item -ItemType Directory -Force d`; `Copy-Item`/`Move-Item`/`Remove-Item` | `test -f f`; `mkdir -p d`; `cp`/`mv`/`rm -f` |
| Count/size | `(Get-Content f).Count`; `(Get-Item f).Length` | `wc -l f`; `stat -c%s f` |
| Ports/kill | `Get-NetTCPConnection -LocalPort 8000`; `Stop-Process -Id PID -Force`; CMD `netstat -ano`; `taskkill /PID PID /F` | `ss -tlnp`; `kill -9 PID` |
| Server | `Start-Process python -ArgumentList "-m http.server 8080 --bind 127.0.0.1" -WorkingDirectory outputs/app -WindowStyle Hidden -PassThru` | `nohup python3 -m http.server 8080 --bind 127.0.0.1 -d outputs/app >/tmp/srv.log 2>&1 &` |
| HTTP | `Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8080` | `curl -sS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8080` |
| Python/uv | `python --version` (`python3` may hit Store stub); `uv run --with pkg s.py`; `.venv\Scripts\python.exe` | `.venv/bin/python`; `uv run` |
| UTF-8 | Use `write_file`/`patch` or `Set-Content -Encoding UTF8`; pass JSON via env vars; skip `node_modules` | UTF-8 default |
| Git | `git status -s`; `git diff --stat`; `git log --oneline -n 10`; `git switch -c feat/x`; `git restore f` | Same |
| Docker | `docker ps`; `docker logs --tail 50 id`; `docker compose up -d`; `docker compose down` | Same |
| Archive | `Expand-Archive a.zip -DestinationPath out -Force`; `Compress-Archive src\* out.zip -Force` | `unzip -o a.zip -d out`; `zip -r out.zip src/` |
| JSON | `Get-Content f.json` piped to `ConvertFrom-Json` | `python3 -m json.tool f.json` |
| GPU/sys | `nvidia-smi`; `Get-CimInstance Win32_VideoController` | `nvidia-smi`; `free -h`; `df -h` |

Prefer `write_file`, `patch`, `read_file`, and `search_files` over shell hacks.
