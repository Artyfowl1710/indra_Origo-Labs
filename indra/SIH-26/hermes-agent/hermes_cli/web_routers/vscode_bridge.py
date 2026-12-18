"""Loopback VS Code Companion & Two-Way IDE Bridge REST + WebSocket routes."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from hermes_cli.vscode_bridge_store import (
    DEFAULT_COMMAND_TIMEOUT_S,
    MAX_DIFF_CONTENT_CHARS,
    get_vscode_bridge_store,
    validate_editor_file_path,
)
from hermes_cli.web_deps import late
from hermes_cli.web_server_chat import _ws_auth_reason, _ws_request_is_allowed

router = APIRouter()
_require_token = late("_require_token")

EXTENSION_ID = "origo-labs.indra-vscode"
MAX_WS_FRAME_BYTES = 1024 * 1024


class VSCodeCommandBody(BaseModel):
    type: str = Field(min_length=1, max_length=64)
    path: Optional[str] = Field(default=None, max_length=1000)
    line: int = Field(default=1, ge=1, le=2_000_000)
    column: int = Field(default=1, ge=1, le=20_000)
    new_content: Optional[str] = Field(default=None, max_length=MAX_DIFF_CONTENT_CHARS)
    title: Optional[str] = Field(default=None, max_length=200)


class VSCodeDiffResolveBody(BaseModel):
    action: str = Field(min_length=1, max_length=32)
    path: Optional[str] = Field(default=None, max_length=1000)


class VSCodeReviewPolicyBody(BaseModel):
    auto_accept: bool


class VSCodeDiffOpenBody(BaseModel):
    path: str = Field(min_length=1, max_length=1000)


def _repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "integrations" / "vscode-indra").is_dir():
            return parent
    return here.parents[5]


def find_vsix_path() -> Optional[Path]:
    env_vsix = os.environ.get("INDRA_VSIX_PATH", "").strip()
    if env_vsix and Path(env_vsix).is_file():
        return Path(env_vsix)

    search_roots: List[Path] = []
    res_dir = os.environ.get("INDRA_RESOURCES_DIR", "").strip()
    if res_dir:
        search_roots.append(Path(res_dir))
    search_roots.extend(Path(__file__).resolve().parents)

    import sys
    search_roots.append(Path(sys.executable).resolve().parent)

    for parent in search_roots:
        for candidate in (
            parent / "integrations" / "vscode-indra" / "dist" / "indra-vscode.vsix",
            parent / "integrations" / "vscode-indra" / "indra-vscode.vsix",
            parent / "vscode" / "indra-vscode.vsix",
            parent / "indra-vscode.vsix",
        ):
            if candidate.is_file():
                return candidate
    return None


def _windows_registry_vscode_cli() -> Optional[str]:
    if os.name != "nt":
        return None
    try:
        import winreg
    except Exception:
        return None

    reg_queries = [
        (winreg.HKEY_CURRENT_USER, r"Software\Classes\Applications\Code.exe\shell\open\command", None),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Classes\Applications\Code.exe\shell\open\command", None),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\App Paths\Code.exe", None),
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\App Paths\Code.exe", None),
    ]
    for hive, subkey, val_name in reg_queries:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                raw, _ = winreg.QueryValueEx(key, val_name)
                text = str(raw or "").strip()
                if not text:
                    continue
                if text.startswith('"') and '"' in text[1:]:
                    exe_str = text[1:text.index('"', 1)]
                else:
                    exe_str = text.split()[0]
                exe_path = Path(exe_str)
                for cli_rel in ("bin/code.cmd", "bin/code-insiders.cmd"):
                    cli_path = exe_path.parent / cli_rel
                    if cli_path.is_file():
                        return str(cli_path)
        except OSError:
            continue
    return None


def find_vscode_cli() -> Optional[str]:
    for name in ("code", "code-insiders", "codium"):
        direct = shutil.which(name)
        if direct:
            return direct
    if os.name == "nt":
        reg_cli = _windows_registry_vscode_cli()
        if reg_cli:
            return reg_cli
        roots = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code",
            Path(os.environ.get("ProgramFiles", "")) / "Microsoft VS Code",
            Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft VS Code",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code Insiders",
            Path(os.environ.get("ProgramFiles", "")) / "Microsoft VS Code Insiders",
        ]
        for base in roots:
            if not str(base).strip():
                continue
            for rel in ("bin/code.cmd", "bin/code-insiders.cmd"):
                candidate = base / rel
                if candidate.is_file():
                    return str(candidate)
    return None


def _installed_extensions(cli_path: str) -> tuple[bool, List[str]]:
    try:
        res = subprocess.run(
            [cli_path, "--list-extensions", "--show-versions"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode != 0:
            return False, []
        lines = [line.strip() for line in (res.stdout or "").splitlines() if line.strip()]
        installed = any(line.lower().startswith(EXTENSION_ID.lower()) for line in lines)
        return installed, lines
    except Exception:
        return False, []


@router.get("/api/vscode/status")
def vscode_status(request: Request) -> Dict[str, Any]:
    _require_token(request)
    store = get_vscode_bridge_store()
    ctx = store.get_context()
    cli = find_vscode_cli()
    vsix = find_vsix_path()
    installed, extensions = _installed_extensions(cli) if cli else (False, [])
    installed_version = ""
    for line in extensions:
        if line.lower().startswith(EXTENSION_ID.lower()) and "@" in line:
            installed_version = line.split("@", 1)[1].strip()
            break
    return {
        "extension_id": EXTENSION_ID,
        "cli_available": bool(cli),
        "cli_path": cli or "",
        "installed": installed,
        "installed_version": installed_version,
        "vsix_available": bool(vsix),
        "vsix_path": str(vsix) if vsix else "",
        "install_command": f'"{cli or "code"}" --install-extension "{vsix}" --force' if vsix else "",
        "connected": ctx["connected"],
        "client_count": ctx["client_count"],
        "extension_version": ctx["extension_version"],
        "workspace_folders": ctx["workspace_folders"],
        "active_file": ctx["active_file"],
        "diagnostics_count": len(ctx["diagnostics"]),
        "auto_accept": bool(ctx.get("auto_accept", False)),
    }


@router.post("/api/vscode/install")
def vscode_install(request: Request) -> Dict[str, Any]:
    _require_token(request)
    cli = find_vscode_cli()
    if not cli:
        raise HTTPException(
            status_code=400,
            detail="VS Code CLI (`code`) was not found on PATH. Install VS Code and ensure the `code` command is enabled.",
        )
    vsix = find_vsix_path()
    if not vsix:
        raise HTTPException(
            status_code=400,
            detail="Packaged extension (integrations/vscode-indra/dist/indra-vscode.vsix) is missing.",
        )
    try:
        res = subprocess.run(
            [cli, "--install-extension", str(vsix), "--force"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail="VS Code CLI executable could not be launched.") from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=504, detail="Timed out installing the VS Code extension.") from exc

    output = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    if res.returncode != 0:
        raise HTTPException(status_code=500, detail=output or "VS Code rejected extension installation.")
    return {
        "ok": True,
        "installed": True,
        "extension_id": EXTENSION_ID,
        "vsix_path": str(vsix),
        "output": output[:2000],
    }


@router.get("/api/vscode/context")
def vscode_get_context(request: Request) -> Dict[str, Any]:
    _require_token(request)
    return get_vscode_bridge_store().get_context()


@router.post("/api/vscode/context")
async def vscode_post_context(request: Request) -> Dict[str, Any]:
    _require_token(request)
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON context payload.") from exc
    try:
        return get_vscode_bridge_store().update_context(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/vscode/command")
async def vscode_post_command(body: VSCodeCommandBody, request: Request) -> Dict[str, Any]:
    _require_token(request)
    store = get_vscode_bridge_store()
    ctx = store.get_context()
    folders = ctx.get("workspace_folders") or []
    cmd_type = body.type.strip()
    if cmd_type not in {"file.open", "diff.propose"}:
        raise HTTPException(status_code=400, detail=f"Unsupported VS Code bridge command: {cmd_type}")
    try:
        safe_path = validate_editor_file_path(body.path, workspace_folders=folders)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload: Dict[str, Any] = {"path": safe_path, "line": body.line, "column": body.column}
    if cmd_type == "diff.propose":
        if body.new_content is None:
            raise HTTPException(status_code=400, detail="new_content is required for diff.propose.")
        payload["new_content"] = body.new_content
        payload["title"] = body.title or f"Indra Proposed Edit: {Path(safe_path).name}"

    return await asyncio.to_thread(
        store.send_command_sync,
        cmd_type,
        payload,
        timeout=DEFAULT_COMMAND_TIMEOUT_S,
    )


@router.get("/api/vscode/diff-changes")
def vscode_get_diff_changes(request: Request) -> Dict[str, Any]:
    _require_token(request)
    store = get_vscode_bridge_store()
    return {"changes": store.get_review_changes(), "auto_accept": store.get_auto_accept_edits()}


@router.post("/api/vscode/review-policy")
def vscode_post_review_policy(body: VSCodeReviewPolicyBody, request: Request) -> Dict[str, Any]:
    _require_token(request)
    return get_vscode_bridge_store().set_auto_accept_edits(body.auto_accept)


@router.post("/api/vscode/diff-open")
async def vscode_post_diff_open(body: VSCodeDiffOpenBody, request: Request) -> Dict[str, Any]:
    _require_token(request)
    store = get_vscode_bridge_store()
    ctx = store.get_context()
    folders = ctx.get("workspace_folders") or []
    try:
        safe_path = validate_editor_file_path(body.path, workspace_folders=folders)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    payload: Dict[str, Any] = {"path": safe_path}
    matched_item: Optional[Dict[str, Any]] = None
    for item in store.get_review_changes():
        if os.path.normcase(str(Path(item["path"]).resolve(strict=False))) == os.path.normcase(safe_path):
            matched_item = item
            payload = item
            break
    if matched_item is None and folders:
        resolved_p = Path(safe_path).resolve(strict=False)
        inside_ws = False
        for folder in folders:
            try:
                if resolved_p.is_relative_to(Path(folder).resolve(strict=False)):
                    inside_ws = True
                    break
            except Exception:
                continue
        if not inside_ws:
            raise HTTPException(status_code=403, detail="Path escapes active VS Code workspace folders.")
    return await asyncio.to_thread(
        store.send_command_sync,
        "diff.open",
        payload,
        timeout=DEFAULT_COMMAND_TIMEOUT_S,
    )


@router.post("/api/vscode/diff-resolve")
def vscode_post_diff_resolve(body: VSCodeDiffResolveBody, request: Request) -> Dict[str, Any]:
    _require_token(request)
    try:
        return get_vscode_bridge_store().resolve_review_change(body.action, body.path)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.websocket("/api/vscode/ws")
async def vscode_ws(ws: WebSocket) -> None:
    if not _ws_request_is_allowed(ws):
        await ws.close(code=4403, reason="VS Code bridge origin/client refused")
        return
    auth_reason, _cred = _ws_auth_reason(ws)
    if auth_reason is not None:
        await ws.close(code=4401, reason=f"auth: {auth_reason}")
        return

    await ws.accept()
    store = get_vscode_bridge_store()
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue(maxsize=64)
    ext_ver = (ws.query_params.get("version") or "").strip()
    client_id = store.register_client(loop, queue, extension_version=ext_ver)
    pending_changes = store.get_review_changes()
    queue.put_nowait(
        {
            "type": "diff.batch.update",
            "payload": {"changes": pending_changes, "auto_accept": store.get_auto_accept_edits()},
        }
    )

    async def writer() -> None:
        try:
            while True:
                frame = await queue.get()
                await ws.send_text(json.dumps(frame, ensure_ascii=False))
        except Exception:
            pass

    writer_task = asyncio.create_task(writer())
    try:
        while True:
            raw = await ws.receive_text()
            if len(raw.encode("utf-8", "replace")) > MAX_WS_FRAME_BYTES:
                await ws.send_text(json.dumps({"type": "error", "message": "Frame exceeds limit"}))
                continue
            try:
                frame = json.loads(raw)
            except json.JSONDecodeError:
                await ws.send_text(json.dumps({"type": "error", "message": "Invalid JSON frame"}))
                continue
            if not isinstance(frame, dict):
                continue
            msg_type = str(frame.get("type") or "").strip().lower()
            if msg_type == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
            elif msg_type == "context.update":
                try:
                    store.update_context(frame.get("payload") or {}, client_id=client_id)
                except ValueError as exc:
                    await ws.send_text(json.dumps({"type": "error", "message": str(exc)}))
            elif msg_type == "command.result":
                cmd_id = str(frame.get("command_id") or "")
                if cmd_id:
                    store.resolve_command(cmd_id, frame.get("payload") or {})
            elif msg_type == "diff.resolve":
                payload = frame.get("payload") or {}
                try:
                    store.resolve_review_change(
                        str(payload.get("action") or ""),
                        str(payload.get("path") or "") or None,
                    )
                except Exception as exc:
                    await ws.send_text(json.dumps({"type": "error", "message": str(exc)}))
            elif msg_type == "review.policy":
                payload = frame.get("payload") or {}
                if not isinstance(payload, dict) or "auto_accept" not in payload or not isinstance(payload.get("auto_accept"), bool):
                    await ws.send_text(json.dumps({"type": "error", "message": "auto_accept boolean is required"}))
                else:
                    store.set_auto_accept_edits(bool(payload["auto_accept"]))
    except WebSocketDisconnect:
        pass
    finally:
        writer_task.cancel()
        store.unregister_client(client_id)
