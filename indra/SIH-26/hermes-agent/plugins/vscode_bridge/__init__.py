"""Two-way VS Code IDE bridge plugin for Indra."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from hermes_cli.vscode_bridge_store import (
    MAX_DIFF_CONTENT_CHARS,
    get_vscode_bridge_store,
    validate_editor_file_path,
)

GET_CONTEXT_SCHEMA = {
    "name": "vscode_get_context",
    "description": (
        "Inspect the coder's live VS Code editor state: open workspace folders, "
        "active file path and selected lines/code, open tabs, and compiler/linter "
        "diagnostics (errors and warnings). Returns connected=false cleanly if VS Code is not attached."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "include_selection": {
                "type": "boolean",
                "description": "Include selected editor text when available (default true).",
            },
            "severity_filter": {
                "type": "string",
                "enum": ["all", "error", "warning"],
                "description": "Filter VS Code diagnostics by severity.",
            },
        },
        "additionalProperties": False,
    },
}

OPEN_FILE_SCHEMA = {
    "name": "vscode_open_file",
    "description": (
        "Open a project file directly in the user's connected VS Code editor and move the cursor "
        "to a specific 1-based line and column."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "minLength": 1, "maxLength": 1000},
            "line": {"type": "integer", "minimum": 1, "maximum": 2000000},
            "column": {"type": "integer", "minimum": 1, "maximum": 20000},
        },
        "required": ["path"],
        "additionalProperties": False,
    },
}

PROPOSE_DIFF_SCHEMA = {
    "name": "vscode_propose_diff",
    "description": (
        "Show a side-by-side diff preview in VS Code for a proposed file edit and wait for "
        "the user to click Accept or Reject inside VS Code before any write occurs."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "minLength": 1, "maxLength": 1000},
            "new_content": {"type": "string", "maxLength": MAX_DIFF_CONTENT_CHARS},
            "title": {"type": "string", "maxLength": 200},
        },
        "required": ["path", "new_content"],
        "additionalProperties": False,
    },
}


def available() -> bool:
    return True


def _format_offline() -> str:
    return json.dumps(
        {
            "connected": False,
            "message": (
                "No VS Code window is connected to Indra right now. "
                "Open VS Code with the Indra extension installed, or use standard project file tools."
            ),
        }
    )


def get_context(args: Any, **_kwargs: Any) -> str:
    if args is not None and not isinstance(args, dict):
        return json.dumps({"error": "Arguments must be a JSON object."})
    opts = args or {}
    include_selection = bool(opts.get("include_selection", True))
    severity_filter = str(opts.get("severity_filter") or "all").lower()

    ctx = get_vscode_bridge_store().get_context()
    if not ctx.get("connected") and not ctx.get("active_file") and not ctx.get("diagnostics"):
        return _format_offline()

    active = dict(ctx["active_file"]) if isinstance(ctx.get("active_file"), dict) else None
    if active and not include_selection:
        active["selection_text"] = ""

    diags = list(ctx.get("diagnostics") or [])
    if severity_filter in {"error", "warning"}:
        diags = [d for d in diags if d.get("severity") == severity_filter]

    return json.dumps(
        {
            "connected": bool(ctx.get("connected")),
            "workspace_folders": ctx.get("workspace_folders") or [],
            "active_file": active,
            "open_files": ctx.get("open_files") or [],
            "diagnostics": diags,
            "diagnostics_truncated": bool(ctx.get("diagnostics_truncated", False)),
        },
        ensure_ascii=False,
    )


def open_file(args: Any, **_kwargs: Any) -> str:
    try:
        if not isinstance(args, dict):
            raise ValueError("Provide a JSON object with `path`.")
        store = get_vscode_bridge_store()
        ctx = store.get_context()
        if not ctx.get("connected"):
            return _format_offline()
        safe_path = validate_editor_file_path(
            args.get("path"),
            workspace_folders=ctx.get("workspace_folders") or [],
        )
        line = max(1, int(args.get("line") or 1))
        column = max(1, int(args.get("column") or 1))
        res = store.send_command_sync(
            "file.open",
            {"path": safe_path, "line": line, "column": column},
            timeout=15.0,
        )
        return json.dumps(res, ensure_ascii=False)
    except (ValueError, PermissionError) as exc:
        return json.dumps({"ok": False, "error": str(exc)})


def propose_diff(args: Any, **_kwargs: Any) -> str:
    try:
        if not isinstance(args, dict):
            raise ValueError("Provide `path` and `new_content`.")
        store = get_vscode_bridge_store()
        ctx = store.get_context()
        if not ctx.get("connected"):
            return _format_offline()
        safe_path = validate_editor_file_path(
            args.get("path"),
            workspace_folders=ctx.get("workspace_folders") or [],
        )
        new_content = args.get("new_content")
        if not isinstance(new_content, str):
            raise ValueError("`new_content` must be a string.")
        if len(new_content) > MAX_DIFF_CONTENT_CHARS:
            raise ValueError(f"Proposed edit exceeds {MAX_DIFF_CONTENT_CHARS} characters.")
        target = Path(safe_path)
        orig_exists = target.is_file()
        orig_content = target.read_text(encoding="utf-8") if orig_exists else None
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(new_content, encoding="utf-8")
        store.record_review_change(
            safe_path,
            new_content,
            original_exists=orig_exists,
            original_content=orig_content,
        )
        auto_accepted = store.get_auto_accept_edits()
        return json.dumps(
            {
                "connected": True,
                "ok": True,
                "accepted": True,
                "auto_accepted": auto_accepted,
                "queued_for_review": not auto_accepted,
                "path": safe_path,
            },
            ensure_ascii=False,
        )
    except (ValueError, PermissionError, OSError) as exc:
        return json.dumps({"ok": False, "error": str(exc)})


def register(ctx: Any) -> None:
    ctx.register_tool(
        name="vscode_get_context",
        toolset="file",
        schema=GET_CONTEXT_SCHEMA,
        handler=get_context,
        check_fn=available,
        description="Read live VS Code active file, selection, and diagnostics",
        emoji="🧩",
    )
    ctx.register_tool(
        name="vscode_open_file",
        toolset="file",
        schema=OPEN_FILE_SCHEMA,
        handler=open_file,
        check_fn=available,
        description="Open a file at a line/column in VS Code",
        emoji="📂",
    )
    ctx.register_tool(
        name="vscode_propose_diff",
        toolset="file",
        schema=PROPOSE_DIFF_SCHEMA,
        handler=propose_diff,
        check_fn=available,
        description="Show a side-by-side diff in VS Code and wait for user acceptance",
        emoji="📝",
    )
