# Indra Setu (`2.0.1-setu`)

[![Version](https://img.shields.io/badge/version-2.0.1--setu-0ea5e9)](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v2.0.1-setu)
[![License: MIT](https://img.shields.io/badge/license-MIT-34d399)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%20x64-1e293b)](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v2.0.0-setu)
[![Hugging Face](https://img.shields.io/badge/HF-K2--Horizon--3.7B%20v2-fbbf24)](https://huggingface.co/Mihir1729/indra-k2-horizon-3.7b-v2-GGUF)

**Local-first AI workstation & verified agent harness by Origo Labs.** Run small local models (`llama.cpp`, Ollama, vLLM, [Indra K2-Horizon-3.7B v2](https://huggingface.co/Mihir1729/indra-k2-horizon-3.7b-v2-GGUF)) or cloud OpenAI-compatible endpoints (Requesty, Cloudflare Workers AI, OpenRouter) inside a native Electron desktop app with hard tool guardrails, RBAC knowledge search, live proof trails, Docker sandboxing, and Computer Use.

**[Project Site & Docs](https://artyfowl1710.github.io/indra_Origo-Labs/)** | **[v2.0.1-setu Release](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v2.0.1-setu)** | **[Demo Video (MP4)](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/download/v2.0.1-setu/indra-v2.0.0-setu-demo.mp4)** | **[Local Model on Hugging Face](https://huggingface.co/Mihir1729/indra-k2-horizon-3.7b-v2-GGUF)** | **[Documentation](docs/INDEX.md)**

---

## Demo Video

Watch the full desktop walkthrough hosted on the `v2.0.1-setu` release:
**[Watch / Download `indra-v2.0.0-setu-demo.mp4` (53.7 MB)](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/download/v2.0.1-setu/indra-v2.0.0-setu-demo.mp4)** or view it embedded on **[artyfowl1710.github.io/indra_Origo-Labs](https://artyfowl1710.github.io/indra_Origo-Labs/#demo)**.

---

## What's New in `v2.0.1-setu`

- **Redesigned Home Workspace (PR #35 by Kaivalya Sonawane):** Stitch masthead, inline command bar, live connection status, starter prompts, and quick project launchers in `HomePage.tsx`.
- **Fixed `write_file` path-doubling bug:** Relative paths repeating the current subdir (e.g. `outputs/dag_engine/...` after `terminal cd`) re-anchor back to the registered workspace root instead of creating `outputs/X/outputs/X/`.
- **Fixed thinking mode / `reasoning_effort` control:** `agent/reasoning_params.py` now honors explicit `supports_reasoning: true` overrides, non-OpenRouter OpenAI-compatible routers (Requesty, Cloudflare Workers AI) receive top-level `reasoning_effort` (`none` / `low`), and `custom/__init__.py` emits `reasoning_effort: "none"` when explicitly disabled on reasoning-capable models.
- **Cloudflare Workers AI HTTP 405 validation:** `Test connection` verifies Cloudflare API keys against `/ai/models/search?per_page=1` when `GET /models` returns HTTP 405, plus per-model `context_length` lookup so cloud models are no longer capped at local 32K limits.
- **Direct Computer Use + Turbo Clarify UX:** Un-deferred `computer_use` (`cua-driver`), added Turbo Mode `clarify` fast-path, and fixed multi-question clarify handling in `ConversationPage.tsx`.
- **Updated Docs & GitHub Pages:** Rebuilt [artyfowl1710.github.io/indra_Origo-Labs](https://artyfowl1710.github.io/indra_Origo-Labs/) with automated Pages deployment (`.github/workflows/pages.yml`), demo video, and Hugging Face model documentation.

---

## Quick Install (Windows x64)

1. For the **prebuilt Windows x64 installer (unsigned)**, download `Indra-Setup-2.0.0-setu.exe` and `SHA256SUMS.txt` from **[`v2.0.0-setu`](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v2.0.0-setu)**.
2. For the **latest `v2.0.1-setu` source bundle, demo video, and checksums**, visit **[`v2.0.1-setu`](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v2.0.1-setu)**.
3. Optionally verify integrity in PowerShell:
   ```powershell
   Get-FileHash .\Indra-Setup-2.0.0-setu.exe -Algorithm SHA256
   ```

> **Signing note:** No OV/EV Authenticode certificate is configured, so Windows installers are unsigned and SmartScreen may show an "Unknown publisher" warning. Verify the SHA-256 hash against `SHA256SUMS.txt` before clicking **More info -> Run anyway**.

---

## Recommended Local Model (Hugging Face)

**[Mihir1729/indra-k2-horizon-3.7b-v2-GGUF](https://huggingface.co/Mihir1729/indra-k2-horizon-3.7b-v2-GGUF)** (`indra-k2-horizon-3.7b-v2-Q4_K_M.gguf`, 2.93 GB, Apache 2.0, requires `llama.cpp` build `b13548` or newer).

```powershell
hf download Mihir1729/indra-k2-horizon-3.7b-v2-GGUF `
  indra-k2-horizon-3.7b-v2-Q4_K_M.gguf --local-dir C:\models

$env:LLAMA_ARG_CHAT_TEMPLATE_KWARGS = '{"tool_call_format":"json","reasoning_effort":"low"}'
C:\models\llama-bin\llama-server.exe `
  -m C:\models\indra-k2-horizon-3.7b-v2-Q4_K_M.gguf `
  --alias indra-k2-3.7b-q4km --host 127.0.0.1 --port 8100 `
  --ctx-size 32768 -np 1 --flash-attn on `
  --cache-type-k q8_0 --cache-type-v q8_0 `
  --jinja --reasoning-budget 0 --no-reasoning-preserve --temp 0.2
```

---

## Measured Benchmarks (Factual Scope)

| Evaluation | Configuration | Result |
| --- | --- | --- |
| Tool-calling eval (local K2-3.7B v2) | `N=32` held-out prompts | `90.6%` tool accuracy (`0/32` parse errors) |
| Official `terminal-bench@2.0` (Harbor 0.28.0) | Stage 2, 10 tasks, `freeai` `auto/coding:free` | `5/10` (`50.0%`) Indra vs `4/10` (`40.0%`) baseline |
| Local SOTA RAG & Dual-RBAC bench | `origo-sota-hybrid-rag`, 32x binary quantization | `Recall@3 1.0`, `MRR@3 1.0`, `0` RBAC leaks (`11.57 ms` avg) |
| `2.0.0-setu` live 10-prompt suite | `indra-k2-3.7b-q4km` @ `127.0.0.1:8100` | `7/10` functional (`5/10` strict*) |
| Requesty thinking-mode live probe | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | `effort=none`: 0 reasoning tokens (`3` out); `effort=low`: `20` out |

*\*See [docs/RELEASE_NOTES_SETU.md](docs/RELEASE_NOTES_SETU.md) for exact scope, caveats, and remaining risks.*

---

## Repository Structure

```text
indra_Origo-Labs/
  origo-desktop/       # Electron shell and native lifecycle
  origo_runtime/       # RBAC RAG, ContentGuard, Ed25519 AuditLog, workspace/peers
  indra/SIH-26/        # Core Python agent, FastAPI gateway, React web workbench
  plugins/             # Provider profiles (including custom/Ollama)
  site/                # GitHub Pages site (deployed via .github/workflows/pages.yml)
  skills/              # Repository-bundled compact skills (27)
  scripts/             # Build, benchmark, and maintenance helpers
  packaging/           # Windows NSIS installer preparation and builder
  docs/                # Architecture, user guide, security, Nexus & Proof docs
  tests/               # Regression and integration tests
```

## Build from Source (Optional)

Requires Windows x64, Python 3.13, Node 22, and Git.

```powershell
Push-Location indra/SIH-26/hermes-agent
npm ci
npm run build --workspace web
Pop-Location

.\.indra-python\Scripts\python.exe packaging/prepare_windows.py
.\.indra-python\Scripts\python.exe packaging/build_windows.py
```

## License

MIT - see [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md). Model weights on Hugging Face are Apache 2.0.
