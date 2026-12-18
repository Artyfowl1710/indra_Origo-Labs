# Indra · Origo Labs — VS Code Companion

Loopback-only VS Code companion extension (`origo-labs.indra-vscode`) that pairs your editor directly with a running Indra Desktop instance on the same machine.

## Key Capabilities

- **Automatic Local Discovery:** Connects to Indra Desktop over loopback (`127.0.0.1`) using the user runtime descriptor (`vscode-runtime.json`), with automatic reconnect every 5s.
- **Two-Way Chat & Project Sync:** Mirrors active workspace chats and project segregation (`workspace_root` / `library_only`) between Indra Desktop and VS Code. Prompts you to grant an ungranted workspace folder as an Indra project.
- **Live Editor Context (Hidden From Bubbles):** Sends active file, selection, and diagnostics to the model while keeping displayed user bubbles clean in both UIs.
- **Non-Blocking Review vs Auto-Accept:**
  - **Review (default):** All modified/created files appear in the sidebar review list (even while Indra is still coding) without blocking execution. Click any file to open a native side-by-side VS Code diff, accept/revert individually, or use **Accept All** / **Reject All**.
  - **Auto:** Applies edits immediately without queueing diffs or showing the review list.
  - Switch between `Edits: Review` and `Edits: Auto` from either VS Code or Indra Desktop (`POST /api/vscode/review-policy`).
- **Thinking Depth & Worked Timer:** Control session thinking depth (`Think: Off / Low / Med / High / Auto`) and see live + persisted `Worked Xmin Ysec` turn durations.

## Build & Install

```powershell
# Compile TypeScript and package dist/indra-vscode.vsix
python integrations/vscode-indra/build_vsix.py

# Install or update in VS Code
code --install-extension integrations/vscode-indra/dist/indra-vscode.vsix --force
```

Reload the VS Code window after installing or updating.

## Settings

- `indra.serverUrl` *(optional)*: Override loopback URL (leave blank for auto-discovery).
- `indra.sessionToken` *(optional)*: Override dashboard session token when using a custom `serverUrl`.
- `indra.includeContextByDefault` *(default `true`)*: Attach active file, selection, and diagnostics to prompts.

## Security Boundaries

- Loopback-only (`127.0.0.1`); rejects non-loopback origins and unauthenticated requests.
- Enforces path traversal checks, workspace-folder scoping on `/api/vscode/diff-open`, and blocks sensitive files (`.env`, `auth.json`, `config.yaml`, `signing-key.pem`, `.git`).
