# Indra Setu (`2.0.0-setu`)

[![Version](https://img.shields.io/badge/version-2.0.0--setu-0ea5e9)](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v2.0.0-setu)
[![License: MIT](https://img.shields.io/badge/license-MIT-34d399)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%20x64-1e293b)](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v2.0.0-setu)

**Local-first AI workstation & verified agent harness by Origo Labs.** Run small local models (`llama.cpp`, Ollama, vLLM, K2-Horizon-3.7B v2) or cloud OpenAI-compatible endpoints inside a native Electron desktop app with hard tool guardrails, RBAC knowledge search, live proof trails, Docker sandboxing, and Computer Use.

**[Download Windows Installer (`v2.0.0-setu`)](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v2.0.0-setu)** | **[Documentation](docs/INDEX.md)** | **[Release Notes](RELEASE_NOTES.md)**

---

## Quick Install (Windows x64, No Cloning Required)

**Release status:** `v2.0.0-setu` has not been published yet. The release page still contains the earlier candidate; no Setu installer is available there today. The steps below describe the intended downloads after the installer passes a clean Windows build.

1. Open the **[`v2.0.0-setu` GitHub Release](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v2.0.0-setu)**.
2. Download `Indra-Setup-2.0.0-setu.exe` and `SHA256SUMS.txt`.
3. Optionally verify integrity in PowerShell:
   ```powershell
   Get-FileHash .\Indra-Setup-2.0.0-setu.exe -Algorithm SHA256
   ```
4. Run the installer. User state, configs, and profiles live safely outside the install directory in `%LOCALAPPDATA%\OrigoLabs\Indra`.

> **Signing note:** No OV/EV Authenticode certificate is configured. Any installer produced from this workspace will be unsigned, so Windows SmartScreen may show an "Unknown publisher" warning. Verify the SHA-256 hash against `SHA256SUMS.txt` before clicking **More info -> Run anyway**.

---

## Key Highlights

- **Local-First Model Routing:** Works with `llama.cpp`, Ollama, vLLM, OpenRouter, Requesty, and custom OpenAI-compatible endpoints. Preserves `terminal` and `file` tools, forwards per-model `temperature`, gates `vision_analyze` on `supports_vision`, and omits `reasoning_effort` for `supports_reasoning: false` models.
- **27 Built-in Compact Skills:** The release bundles 27 reusable skill folders, including `cli-win-linux-cheatsheet`, detached localhost web serving (`web-app-localhost`), API templates, dark 16:9 PPTX (`pptx-dark-deck`), CSV/SQL analysis, security checks, Python debugging, study guides, quizzes, and resume tailoring. First launch seeds missing skills into the profile and keeps existing user copies intact.
- **Nexus & Proof + Audit Trails:** Live `state.db` session metrics, `verification_evidence.db` receipts, Ed25519 hash-chained audit logs, and strict disk-existence verification before rendering artifact preview chips.
- **Approvals, RBAC & Opt-In Turbo Mode:** Human-in-the-loop approval gates, SQL-enforced RBAC document rules (`read_allowed` | `execute_without_view` | `denied`), peer federation, and one-click **Turbo Mode** (`permission_mode == "turbo"`) that bypasses prompts while keeping loop guardrails and audit logging active.
- **Docker Sandbox & Computer Use:** Windows Docker Desktop path discovery with 8s WSL2-safe daemon/image probing, plus `cua-driver` desktop Computer Use support.

---

## Measured Benchmarks (Factual Scope)

| Evaluation | Configuration | Result |
| --- | --- | --- |
| Tool-calling eval (local K2-3.7B v2) | `N=32` prompts | `90.6%` tool accuracy |
| Official `terminal-bench@2.0` (Harbor 0.28.0) | Stage 2, 10 tasks, `freeai` `auto/coding:free` | `5/10` (`50.0%`) Indra vs `4/10` (`40.0%`) baseline |
| Local SOTA RAG & Dual-RBAC bench | `origo-sota-hybrid-rag`, 32x binary quantization | `Recall@3 1.0`, `MRR@3 1.0`, `0` RBAC leaks (`11.57 ms` avg) |
| `2.0.0-setu` live 10-prompt suite | `indra-k2-3.7b-q4km` @ `127.0.0.1:8100` | `7/10` functional (`5/10` strict*) |
| Full Python regression suite | Automated `unittest` | `171` passed, `1` host-specific skip |
| Desktop JavaScript suite | Node.js test runner | `13/13` passed |

*\*See [docs/RELEASE_NOTES_SETU.md](docs/RELEASE_NOTES_SETU.md) for exact scope, caveats, and remaining risks.*

---

## Repository Structure

```text
indra_Origo-Labs/
  origo-desktop/       # Electron shell and native lifecycle
  origo_runtime/       # RBAC RAG, ContentGuard, Ed25519 AuditLog, workspace/peers
  indra/SIH-26/        # Core Python agent, FastAPI gateway, React web workbench
  plugins/             # Provider profiles (including custom/Ollama)
  skills/              # Repository-bundled skills
  scripts/             # Build, benchmark, and maintenance helpers
  packaging/           # Windows NSIS installer preparation and builder
  docs/                # Architecture, user guide, security, Nexus & Proof docs
  tests/               # Regression and integration tests
```

---

## Build from Source (Optional)

Requires Windows x64, Python 3.13, Node 22, and Git.

```powershell
# 1. Build the React workbench
Push-Location indra/SIH-26/hermes-agent
npm ci
npm run build --workspace web
Pop-Location

# 2. Prepare pinned build inputs & assemble the unsigned NSIS installer
.\.indra-python\Scripts\python.exe packaging/prepare_windows.py
.\.indra-python\Scripts\python.exe packaging/build_windows.py
```

Installer and portable archive outputs are written to `release-assets/` with `SHA256SUMS.txt`. To sign builds with an Authenticode certificate, set up a trusted OV/EV cert in the Windows certificate store or `.pfx` and sign the assembled `.exe` + installer with `signtool.exe` (`signtool verify /pa`) before publishing.

## License

MIT - see [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md).
