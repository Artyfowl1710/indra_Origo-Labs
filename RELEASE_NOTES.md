# Indra 2.0.0-setu (Origo Labs)

**Indra Setu** is the local-first desktop AI harness and workstation from Origo Labs, built on a native Electron + Python/FastAPI core with verified tool execution, RBAC knowledge indexing, peer federation, Docker sandbox support, Computer Use (`cua-driver`), and a 27-skill compact pack tuned for small local models.

See [docs/INDEX.md](docs/INDEX.md) for the full architecture, user guide, local-model setup, security/permissions, and Nexus & Proof manuals, and [docs/RELEASE_NOTES_SETU.md](docs/RELEASE_NOTES_SETU.md) for detailed release changes and known risks.

## Highlights in 2.0.0-setu
- **Dashboard terminal workspace pinning:** Dashboard-created terminal sessions now register their active workspace for both gateway and agent session IDs, so tool calls keep running from the selected project directory.
- **Reliable local-model tool routing & context hygiene:** Dashboard chats preserve `terminal` and `file` tools, inject compact `Workspace & Output Rules`, gate `vision_analyze` on `supports_vision`, omit `reasoning_effort` for `supports_reasoning: false` / `off`, cap `read_file` inline without spillover loops, and enforce `identical_call` (warn 2 / halt 3) and `blocked_tool` (halt 2) guardrails.
- **Strict artifact verification:** `POST /api/indra/workspace/artifacts/verify` verifies real `Path.is_file()` inside allowed workspace roots before rendering Preview chips (blocking traversal, URLs, and symlinks).
- **27 bundled compact skills:** The reusable skill folders now live in the public `skills/` source tree and are copied into a fresh Indra profile on first launch. Existing profile skills are preserved. Coverage includes local web serving, CLI work, CSV/SQL, document and slide generation, debugging, security review, study help, and career materials.
- **Windows Docker Sandbox & Computer Use:** Added Windows Docker Desktop discovery paths, 8s WSL2-safe daemon probing with image verification, and enabled `computer_use` (`cua-driver 0.24.0`).
- **Turbo Mode, Knowledge Studio, Peers & Live Proof:** Zero-prompt `permission_mode == "turbo"` (keeping loop guardrails + Ed25519 audit logs active) and live `Nexus & Proof` telemetry.

## Release Notes & Security Scope
- Source bundle excludes `data/`, `.env`, API keys, user profiles, paired accounts, `node_modules/`, `.indra-python/`, and large model weights.
- Windows NSIS installer packaging reads `VERSION` dynamically. The current build host rejects the bundled NSIS compiler with WinError 623; no installer is claimed until the compiler succeeds. The build still creates a validated portable candidate and checksum when NSIS is unavailable.
