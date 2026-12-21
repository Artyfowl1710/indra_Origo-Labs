# Indra Setu Release Notes (2.0.0-setu)

**Indra Setu** is the Origo Labs local-first Windows desktop release, with project-pinned terminal sessions, compact built-in skills, hardened Docker support, and a Python/Electron runtime.

## Release Highlights

0. **Dashboard Terminal Workspace Pinning**: Dashboard-created terminal sessions register the active workspace under both gateway and agent session IDs, keeping terminal tool calls in the selected project directory.

1. **Reliable Local-Model Tool Routing & Guardrails**:
   - Dashboard workspace chats preserve configured `terminal` and `file` toolsets (`read_file`, `write_file`, `patch`, `search_files`) and inject a compact `Workspace & Output Rules` block (`cwd`, relative paths without repeating the folder name, deliverables in `outputs/`, require `exit_code == 0` + disk existence).
   - `vision_analyze` is excluded automatically for text-only models (`supports_vision: false`), and `browser_guidance` is injected only when `browser` is enabled.
   - `supports_reasoning: false` omits `reasoning_effort` (and skips `think: false` on non-thinking Ollama models) via `agent/reasoning_params.py`, `agent/chat_completion_helpers.py`, and `plugins/model-providers/custom/__init__.py`.
   - Per-model `temperature` from `config.yaml` is forwarded cleanly to custom OpenAI-compatible endpoints, and UI reasoning defaults to `low`.
   - `tool_loop_guardrails` enforces `blocked_tool: 2` plus consecutive identical `(tool_name, normalized_args)` detection (`warn_after.identical_call: 2`, `hard_stop_after.identical_call: 3`) even on `exit_code == 0`.
   - `read_file` is capped at `min(32_000, default_result_size)` (`19,660` chars on 32K context models) with inline head+tail truncation so it never triggers persist->read->persist loops.
   - `MessageArtifactCards` verifies paths via `POST /api/indra/workspace/artifacts/verify` before rendering Preview chips (blocking traversal, URLs, symlinks/junctions, and outside-root paths).
2. **27 Built-in Compact Skills**:
   - Added 27 reusable skill folders under the public `skills/` source tree, including local web serving, CSV/SQL, document and slide generation, debugging, security review, and study/career tasks.
   - The desktop seeds missing bundled skills into a new profile on first launch and leaves existing user skill folders intact.
   - Local web serving reserves inference ports `8100`, `11434`, and `63294`, trying `8080` first and `5175+` as fallback.
3. **Windows Docker Sandbox & Computer Use**:
   - `tools/environments/docker.py` searches Windows Docker Desktop install locations in addition to macOS paths.
   - `hermes_cli/web_routers/tools.py` `_probe_docker_backend()` uses `find_docker()`, suppresses console windows, uses an 8s timeout for WSL2 wake-up, and verifies the configured `docker_image` exists.
   - Enabled `computer_use` (`cua-driver 0.24.0`) in `platform_toolsets.cli` and removed it from `agent.disabled_toolsets`.
4. **Zero-Prompt Turbo Mode & Live Nexus/Proof**:
   - `permission_mode == "turbo"` bypasses confirmation prompts across tools, `ContentGuard`, write guards, plugins, and `lazy_deps` while keeping `tool_loop_guardrails` and Ed25519 `AuditLog` active.
   - `Nexus & Proof` reads live `state.db`, `verification_evidence.db`, and `outputs/` benchmarks with zero hardcoded schedule models.
5. **Deep Repository Cleanup**:
   - Cleared obsolete docs, hackathon presets, demo edits, cached installers, backup Python virtualenvs, `.tbench-venv`, stale rollback snapshots, `__pycache__`, and empty folders (~3.3+ GB reclaimed).

## Known Limitations & Remaining Risks
- `browser` remains in `agent.disabled_toolsets` while `browser.backend` defaults to `browser-use` CLI (not installed); local Playwright + Chromium are present if switched later.
- `agent/background_review.py` relies on review prompt discipline to avoid summarizing failed attempts into memory.
- `tools/file_tools_write_guards.py` caches resolved config/home paths for the process lifetime.
- Resuming older sessions in `state.db` restores their persisted `model_config`; updated `config.yaml` defaults apply to new chats.
- Custom provider entries do not yet enforce a `supports_tools: false` gate.
- Internal directory `indra/SIH-26/hermes-agent/` retains its existing path so launchers, tests, and imports continue to work cleanly.
- The local NSIS compiler exits at process startup with Windows WinError 623 (Illegal System DLL Relocation). The portable candidate can be validated separately; an installer is not available until an NSIS build succeeds.
- Any installer will be unsigned unless an Authenticode certificate is configured, and still needs second-PC install/uninstall acceptance.
