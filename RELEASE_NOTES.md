# Indra Setu `2.0.1-setu` (Origo Labs)

**Indra Setu** is the local-first desktop AI harness and workstation from Origo Labs, built on a native Electron + Python/FastAPI core with verified tool execution, RBAC knowledge indexing, peer federation, Docker sandbox support, Computer Use (`cua-driver`), and a 27-skill compact pack tuned for small local models.

- **Project Site:** [artyfowl1710.github.io/indra_Origo-Labs](https://artyfowl1710.github.io/indra_Origo-Labs/)
- **Demo Video:** [`indra-v2.0.0-setu-demo.mp4` (53.7 MB)](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/download/v2.0.1-setu/indra-v2.0.0-setu-demo.mp4)
- **Local Model (Hugging Face):** [`Mihir1729/indra-k2-horizon-3.7b-v2-GGUF`](https://huggingface.co/Mihir1729/indra-k2-horizon-3.7b-v2-GGUF)
- **Full Manuals:** [docs/INDEX.md](docs/INDEX.md) and [docs/RELEASE_NOTES_SETU.md](docs/RELEASE_NOTES_SETU.md)

## What's New in `2.0.1-setu`
- **Redesigned Home Workspace (PR #35 by Kaivalya Sonawane):** Stitch masthead, command bar, live connection status, starter prompts, and quick project launchers (`HomePage.tsx`, `indra.css`).
- **Path-doubling fix (`tools/file_tools_paths.py`):** Prevents `write_file` / `patch` from creating nested `outputs/X/outputs/X/` directories after `terminal cd` moves the recorded shell cwd inside a subdirectory of the registered workspace root.
- **Thinking-mode & `reasoning_effort` fix:** `agent/reasoning_params.py` now honors explicit `supports_reasoning: true` overrides, `agent/transports/chat_completions.py` sends top-level `reasoning_effort` (`none` / `low`) for non-OpenRouter OpenAI-compatible routers (Requesty, Cloudflare Workers AI), and `plugins/model-providers/custom/__init__.py` emits `reasoning_effort: "none"` when explicitly disabled on reasoning-capable models.
- **Cloudflare Workers AI HTTP 405 validation (`hermes_cli/web_routers/config_env.py`):** When `GET /models` returns HTTP 405, Cloudflare endpoints verify auth via `/ai/models/search?per_page=1` and explain how to add model IDs manually.
- **Per-model `context_length` (`agent/model_metadata.py`):** Reads `providers.<p>.models.<m>.context_length` so cloud models are no longer capped by local 32K defaults.
- **Direct Computer Use + Turbo Clarify UX:** Un-deferred `computer_use` (`tools/tool_search.py`), added Turbo Mode `clarify` fast-path (`tui_gateway/server.py`), and fixed batch/multi-question clarify handling (`ConversationPage.tsx`).
- **GitHub Pages + Documentation Refresh:** Added `.github/workflows/pages.yml` and static site under `site/` with embedded demo video and Hugging Face model documentation.
- **Regression Tests:** Added `tests/tools/test_path_doubling_and_reasoning_fix.py` and updated `tests/test_partA_25skills.py` to avoid failing in CI when local private `data/indra-auto-home/config.yaml` is absent.

## Carried Over from `2.0.0-setu`
- Dashboard terminal workspace pinning, `Workspace & Output Rules`, `read_file` budget cap, `identical_call` (warn 2 / halt 3) and `blocked_tool` (halt 2) guardrails.
- Strict artifact verification (`POST /api/indra/workspace/artifacts/verify`).
- 27 bundled compact skills seeded safely into new profiles.
- Windows Docker Desktop discovery + 8s WSL2-safe daemon/image probing.
- Zero-prompt `permission_mode == "turbo"` with loop guardrails + Ed25519 audit logging active.

## Release Assets & Packaging Notes
- **`v2.0.1-setu`** ships the patched source bundle (`indra-setu-2.0.1-setu-source-bundle.zip`), walkthrough demo video (`indra-v2.0.0-setu-demo.mp4`), and `SHA256SUMS.txt`.
- The unsigned Windows x64 NSIS installer from the previous build remains downloadable at [`v2.0.0-setu`](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v2.0.0-setu) (NSIS compiler was not present in the local PATH for a `2.0.1-setu` EXE rebuild).
- Source bundles exclude `data/`, `.env`, API keys, user profiles, paired accounts, `node_modules/`, `.indra-python/`, and model weights.
