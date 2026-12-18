"""Loopback VS Code IDE bridge state store, validation, and runtime discovery.

Tracks live editor context pushed from connected VS Code extensions on 127.0.0.1
and dispatches native IDE actions (open file, propose diff) over WebSocket.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import secrets
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

MAX_WORKSPACE_FOLDERS = 20
MAX_OPEN_FILES = 50
MAX_DIAGNOSTICS = 200
MAX_SELECTION_CHARS = 16_000
MAX_MESSAGE_CHARS = 1_000
MAX_DIFF_CONTENT_CHARS = 512_000
DEFAULT_COMMAND_TIMEOUT_S = 90.0

_BLOCKED_BASENAMES = frozenset({".env", "auth.json", "config.yaml", "signing-key.pem"})
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _clean_text(value: Any, *, limit: int) -> str:
    text = str(value or "").replace("\x00", "")
    if len(text) > limit:
        return text[:limit]
    return text


def validate_editor_file_path(raw_path: Any, *, workspace_folders: Optional[List[str]] = None) -> str:
    """Validate and normalize a file path targeted for VS Code display/diff."""
    raw = str(raw_path or "").strip()
    if not raw or "\x00" in raw:
        raise ValueError("A valid file path is required.")
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        if workspace_folders:
            base = Path(workspace_folders[0]).resolve(strict=False)
            resolved = (base / candidate).resolve(strict=False)
            if not resolved.is_relative_to(base):
                raise PermissionError("Relative path escapes the active workspace folder.")
        else:
            raise ValueError("Provide an absolute file path or open a workspace folder in VS Code.")
    else:
        if ".." in candidate.parts:
            raise PermissionError("Path traversal segments are not allowed.")
        resolved = candidate.resolve(strict=False)

    lower_parts = [p.lower() for p in resolved.parts]
    if ".git" in lower_parts:
        raise PermissionError("Access to internal .git metadata is blocked.")
    name = resolved.name.lower()
    if name in _BLOCKED_BASENAMES or name.startswith(".env."):
        raise PermissionError(f"Access to sensitive file {resolved.name!r} is blocked.")
    return str(resolved)


def sanitize_context_payload(payload: Any) -> Dict[str, Any]:
    """Normalize and bound VS Code editor context so oversized payloads cannot DoS state."""
    if not isinstance(payload, dict):
        raise ValueError("Context payload must be a JSON object.")

    raw_folders = payload.get("workspace_folders") or []
    if not isinstance(raw_folders, list):
        raise ValueError("workspace_folders must be a list.")
    workspace_folders = [
        _clean_text(item, limit=500)
        for item in raw_folders[:MAX_WORKSPACE_FOLDERS]
        if isinstance(item, str) and item.strip()
    ]

    raw_open = payload.get("open_files") or []
    if not isinstance(raw_open, list):
        raise ValueError("open_files must be a list.")
    open_files = [
        _clean_text(item, limit=500)
        for item in raw_open[:MAX_OPEN_FILES]
        if isinstance(item, str) and item.strip()
    ]

    active_file: Optional[Dict[str, Any]] = None
    raw_active = payload.get("active_file")
    if isinstance(raw_active, dict) and str(raw_active.get("path") or "").strip():
        active_file = {
            "path": _clean_text(raw_active.get("path"), limit=500),
            "language": _clean_text(raw_active.get("language"), limit=64),
            "line": max(1, int(raw_active.get("line") or 1)),
            "column": max(1, int(raw_active.get("column") or 1)),
            "line_count": max(0, int(raw_active.get("line_count") or 0)),
            "is_dirty": bool(raw_active.get("is_dirty", False)),
            "selection_start_line": max(1, int(raw_active.get("selection_start_line") or raw_active.get("line") or 1)),
            "selection_end_line": max(1, int(raw_active.get("selection_end_line") or raw_active.get("line") or 1)),
            "selection_text": _clean_text(raw_active.get("selection_text"), limit=MAX_SELECTION_CHARS),
        }

    raw_diags = payload.get("diagnostics") or []
    if not isinstance(raw_diags, list):
        raise ValueError("diagnostics must be a list.")
    diagnostics: List[Dict[str, Any]] = []
    for item in raw_diags[:MAX_DIAGNOSTICS]:
        if not isinstance(item, dict):
            continue
        file_path = _clean_text(item.get("file"), limit=500).strip()
        message = _clean_text(item.get("message"), limit=MAX_MESSAGE_CHARS).strip()
        if not file_path or not message:
            continue
        severity = _clean_text(item.get("severity") or "error", limit=16).lower()
        if severity not in {"error", "warning", "info", "hint"}:
            severity = "error"
        diagnostics.append(
            {
                "file": file_path,
                "line": max(1, int(item.get("line") or 1)),
                "column": max(1, int(item.get("column") or 1)),
                "severity": severity,
                "message": message,
                "source": _clean_text(item.get("source"), limit=64),
            }
        )

    return {
        "workspace_folders": workspace_folders,
        "active_file": active_file,
        "open_files": open_files,
        "diagnostics": diagnostics,
        "diagnostics_truncated": len(raw_diags) > MAX_DIAGNOSTICS,
        "extension_version": _clean_text(payload.get("extension_version"), limit=40),
        "updated_at": time.time(),
    }


def _empty_context() -> Dict[str, Any]:
    return {
        "workspace_folders": [],
        "active_file": None,
        "open_files": [],
        "diagnostics": [],
        "diagnostics_truncated": False,
        "extension_version": "",
        "updated_at": 0.0,
    }


@dataclass
class _PendingReviewChange:
    path: str
    original_exists: bool
    original_content: Optional[str]
    new_content: str
    is_new_file: bool
    updated_at: float = field(default_factory=time.time)


@dataclass
class _ConnectedClient:
    client_id: str
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue
    extension_version: str = ""
    connected_at: float = field(default_factory=time.time)
    last_seen_at: float = field(default_factory=time.time)
    context: Dict[str, Any] = field(default_factory=_empty_context)


class VSCodeBridgeStore:
    """Thread-safe bridge coordinating VS Code WS clients and Indra tool/REST callers."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._clients: Dict[str, _ConnectedClient] = {}
        self._active_client_id: Optional[str] = None
        self._context: Dict[str, Any] = _empty_context()
        self._pending: Dict[str, concurrent.futures.Future] = {}
        self._pending_clients: Dict[str, str] = {}
        self._review_changes: Dict[str, _PendingReviewChange] = {}
        self._auto_accept_edits: bool = False

    def register_client(
        self,
        loop: asyncio.AbstractEventLoop,
        queue: asyncio.Queue,
        *,
        extension_version: str = "",
    ) -> str:
        client_id = uuid.uuid4().hex
        with self._lock:
            self._clients[client_id] = _ConnectedClient(
                client_id=client_id,
                loop=loop,
                queue=queue,
                extension_version=_clean_text(extension_version, limit=40),
            )
            self._active_client_id = client_id
        return client_id

    def unregister_client(self, client_id: str) -> None:
        with self._lock:
            self._clients.pop(client_id, None)
            if self._active_client_id == client_id:
                self._active_client_id = next(reversed(self._clients), None)
            for cmd_id, owner_cid in list(self._pending_clients.items()):
                if owner_cid == client_id or not self._clients:
                    fut = self._pending.pop(cmd_id, None)
                    self._pending_clients.pop(cmd_id, None)
                    if fut is not None and not fut.done():
                        fut.set_exception(ConnectionError("VS Code extension disconnected."))

    def update_context(self, payload: Any, *, client_id: Optional[str] = None) -> Dict[str, Any]:
        cleaned = sanitize_context_payload(payload)
        with self._lock:
            self._context = cleaned
            if client_id and client_id in self._clients:
                client = self._clients[client_id]
                client.last_seen_at = time.time()
                client.context = cleaned
                if cleaned.get("extension_version"):
                    client.extension_version = cleaned["extension_version"]
                self._active_client_id = client_id
        return dict(cleaned)

    def get_context(self) -> Dict[str, Any]:
        with self._lock:
            active = self._clients.get(self._active_client_id or "") if self._active_client_id else None
            base_ctx = dict(active.context if active else self._context)
            merged_folders: List[str] = []
            seen_folders: set[str] = set()
            for client in [active, *self._clients.values()]:
                if client is None:
                    continue
                for folder in client.context.get("workspace_folders") or ():
                    norm = os.path.normcase(str(folder))
                    if norm and norm not in seen_folders:
                        seen_folders.add(norm)
                        merged_folders.append(folder)
            if merged_folders:
                base_ctx["workspace_folders"] = merged_folders[:MAX_WORKSPACE_FOLDERS]
            return {
                "connected": bool(self._clients),
                "client_count": len(self._clients),
                "extension_version": (active.extension_version if active else base_ctx.get("extension_version")) or "",
                "last_seen_at": active.last_seen_at if active else base_ctx.get("updated_at", 0.0),
                "auto_accept": self._auto_accept_edits,
                **base_ctx,
            }

    def _select_client_locked(self, target_path: Optional[str] = None) -> Optional[_ConnectedClient]:
        active = self._clients.get(self._active_client_id or "") if self._active_client_id else None
        candidates: List[_ConnectedClient] = []
        if active is not None:
            candidates.append(active)
        for client in reversed(list(self._clients.values())):
            if client is not active:
                candidates.append(client)
        if not candidates:
            return None
        if target_path:
            try:
                resolved = Path(target_path).resolve(strict=False)
                for client in candidates:
                    for folder in client.context.get("workspace_folders") or ():
                        try:
                            if resolved.is_relative_to(Path(folder).resolve(strict=False)):
                                return client
                        except Exception:
                            continue
            except Exception:
                pass
        return candidates[0]

    def resolve_command(self, command_id: str, result: Any) -> bool:
        with self._lock:
            fut = self._pending.pop(command_id, None)
            self._pending_clients.pop(command_id, None)
        if fut is None or fut.done():
            return False
        fut.set_result(result if isinstance(result, dict) else {"ok": bool(result)})
        return True

    def _notify_client_cancel(self, client_id: Optional[str], command_id: str, reason: str) -> None:
        with self._lock:
            client = self._clients.get(client_id or "") if client_id else None
        if client is None:
            return
        try:
            frame = {"type": "command.cancel", "command_id": command_id, "payload": {"reason": reason}}
            client.loop.call_soon_threadsafe(client.queue.put_nowait, frame)
        except Exception:
            pass

    def _serialize_review_changes_locked(self) -> List[Dict[str, Any]]:
        ordered = sorted(self._review_changes.values(), key=lambda c: c.updated_at)
        return [
            {
                "path": c.path,
                "file_name": Path(c.path).name,
                "original_exists": c.original_exists,
                "original_content": c.original_content if c.original_exists else "",
                "new_content": c.new_content,
                "is_new_file": c.is_new_file,
                "updated_at": c.updated_at,
            }
            for c in ordered
        ]

    def _broadcast_review_changes_locked(self, target_path: Optional[str] = None) -> None:
        payload = {
            "changes": self._serialize_review_changes_locked(),
            "auto_accept": self._auto_accept_edits,
        }
        frame = {"type": "diff.batch.update", "payload": payload}
        targets: List[_ConnectedClient] = []
        if target_path:
            matched = self._select_client_locked(target_path)
            if matched is not None:
                targets.append(matched)
        for c in self._clients.values():
            if c not in targets:
                targets.append(c)
        for client in targets:
            try:
                client.loop.call_soon_threadsafe(client.queue.put_nowait, frame)
            except Exception:
                pass
        try:
            from tui_gateway import server as _gw
            _gw._broadcast_global_event("vscode.diff.changed", payload)
        except Exception:
            pass

    def get_auto_accept_edits(self) -> bool:
        with self._lock:
            return self._auto_accept_edits

    def set_auto_accept_edits(self, enabled: bool) -> Dict[str, Any]:
        """Toggle whether VS Code edits are auto-accepted or kept under review."""
        flag = bool(enabled)
        auto_accepted_paths: List[str] = []
        with self._lock:
            self._auto_accept_edits = flag
            if flag and self._review_changes:
                auto_accepted_paths = [entry.path for entry in self._review_changes.values()]
                self._review_changes.clear()
            self._broadcast_review_changes_locked()
            remaining = self._serialize_review_changes_locked()
        return {
            "ok": True,
            "auto_accept": flag,
            "resolved": auto_accepted_paths,
            "changes": remaining,
        }

    def get_review_changes(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._serialize_review_changes_locked()

    def record_review_change(
        self,
        target_path: str,
        new_content: str,
        *,
        original_exists: bool,
        original_content: Optional[str],
    ) -> None:
        """Record/update a non-blocking pending file change for VS Code batch review."""
        resolved_str = str(Path(target_path).resolve(strict=False))
        norm_key = os.path.normcase(resolved_str)
        with self._lock:
            if self._auto_accept_edits:
                if norm_key in self._review_changes:
                    self._review_changes.pop(norm_key, None)
                    self._broadcast_review_changes_locked(resolved_str)
                return
            existing = self._review_changes.get(norm_key)
            if existing is None:
                if original_exists and original_content == new_content:
                    return
                self._review_changes[norm_key] = _PendingReviewChange(
                    path=resolved_str,
                    original_exists=bool(original_exists),
                    original_content=original_content if original_exists else None,
                    new_content=new_content,
                    is_new_file=not bool(original_exists),
                )
            else:
                if existing.original_exists and existing.original_content == new_content:
                    self._review_changes.pop(norm_key, None)
                else:
                    existing.new_content = new_content
                    existing.updated_at = time.time()
            self._broadcast_review_changes_locked(resolved_str)

    def resolve_review_change(self, action: str, path: Optional[str] = None) -> Dict[str, Any]:
        """Accept or reject one or all pending VS Code file edits."""
        act = str(action or "").strip().lower()
        if act not in {"accept", "reject", "accept_all", "reject_all"}:
            raise ValueError(f"Unsupported diff action: {action!r}")

        with self._lock:
            if act in {"accept_all", "reject_all"}:
                targets = list(self._review_changes.items())
            else:
                if not path:
                    raise ValueError("`path` is required for single-file accept or reject.")
                norm_key = os.path.normcase(str(Path(path).resolve(strict=False)))
                entry = self._review_changes.get(norm_key)
                if entry is None:
                    return {"ok": True, "action": act, "resolved": [], "changes": self._serialize_review_changes_locked()}
                targets = [(norm_key, entry)]

        resolved_paths: List[str] = []
        if act in {"reject", "reject_all"}:
            with self._lock:
                folders = self.get_context().get("workspace_folders") or []
            for _k, entry in targets:
                safe = validate_editor_file_path(entry.path, workspace_folders=folders or [str(Path(entry.path).parent)])
                target_file = Path(safe)
                if entry.original_exists and entry.original_content is not None:
                    target_file.parent.mkdir(parents=True, exist_ok=True)
                    target_file.write_text(entry.original_content, encoding="utf-8")
                else:
                    target_file.unlink(missing_ok=True)
                resolved_paths.append(entry.path)
        else:
            resolved_paths = [entry.path for _k, entry in targets]

        with self._lock:
            for key, _entry in targets:
                self._review_changes.pop(key, None)
            self._broadcast_review_changes_locked()
            remaining = self._serialize_review_changes_locked()

        return {
            "ok": True,
            "action": act,
            "resolved": resolved_paths,
            "changes": remaining,
        }

    def send_command_sync(
        self,
        command_type: str,
        payload: Dict[str, Any],
        *,
        timeout: float = DEFAULT_COMMAND_TIMEOUT_S,
    ) -> Dict[str, Any]:
        with self._lock:
            target_path = str(payload.get("path") or "").strip() if isinstance(payload, dict) else ""
            client = self._select_client_locked(target_path or None)
            if client is None:
                return {
                    "connected": False,
                    "ok": False,
                    "error": "No VS Code window is currently connected to Indra.",
                }
            command_id = uuid.uuid4().hex
            fut: concurrent.futures.Future = concurrent.futures.Future()
            self._pending[command_id] = fut
            self._pending_clients[command_id] = client.client_id
            frame = {"type": command_type, "command_id": command_id, "payload": payload}
            client.loop.call_soon_threadsafe(client.queue.put_nowait, frame)

        try:
            response = fut.result(timeout=max(1.0, min(float(timeout), 300.0)))
            if isinstance(response, dict):
                return {"connected": True, **response}
            return {"connected": True, "ok": True, "result": response}
        except concurrent.futures.TimeoutError:
            with self._lock:
                self._pending.pop(command_id, None)
                owner_cid = self._pending_clients.pop(command_id, None)
            self._notify_client_cancel(owner_cid, command_id, "timed_out")
            return {
                "connected": True,
                "ok": False,
                "timed_out": True,
                "error": f"Timed out waiting for VS Code response to {command_type}.",
            }
        except Exception as exc:
            with self._lock:
                self._pending.pop(command_id, None)
                self._pending_clients.pop(command_id, None)
            return {"connected": False, "ok": False, "error": str(exc)}


_STORE = VSCodeBridgeStore()


def get_vscode_bridge_store() -> VSCodeBridgeStore:
    return _STORE


def _runtime_descriptor_paths(hermes_home: Path) -> List[Path]:
    paths = [hermes_home / "vscode-runtime.json"]
    home_pointer = Path.home() / ".indra" / "vscode-runtime.json"
    if home_pointer.resolve(strict=False) != paths[0].resolve(strict=False):
        paths.append(home_pointer)
    return paths


def _atomic_write_json(target: Path, payload: Dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, separators=(",", ":"))
    tmp_name = ""
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=str(target.parent), prefix=f"{target.name}.", suffix=".tmp", delete=False
        ) as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
            tmp_name = fh.name
        if not sys.platform.startswith("win"):
            os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    except Exception:
        if tmp_name:
            Path(tmp_name).unlink(missing_ok=True)
        raise


def write_vscode_runtime_file(
    *,
    host: str,
    port: int,
    session_token: str,
    hermes_home: Path,
    auth_required: bool = False,
) -> None:
    """Publish loopback VS Code discovery metadata in user runtime directories only."""
    clean_host = (host or "").strip().lower()
    if auth_required or clean_host not in _LOOPBACK_HOSTS or not session_token or port <= 0:
        return
    connect_host = "127.0.0.1" if clean_host in {"localhost", "::1"} else clean_host
    payload = {
        "origin": f"http://{connect_host}:{int(port)}",
        "ws_url": f"ws://{connect_host}:{int(port)}/api/ws",
        "vscode_ws_url": f"ws://{connect_host}:{int(port)}/api/vscode/ws",
        "pid": os.getpid(),
        "session_token": session_token,
        "hermes_home": str(hermes_home),
        "updated_at": time.time(),
    }
    for path in _runtime_descriptor_paths(hermes_home):
        try:
            _atomic_write_json(path, payload)
        except Exception:
            pass


def remove_vscode_runtime_file(hermes_home: Path) -> None:
    """Remove runtime discovery files owned by this backend PID on clean shutdown."""
    pid = os.getpid()
    for path in _runtime_descriptor_paths(hermes_home):
        try:
            if not path.is_file():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("pid") not in (None, pid):
                continue
            path.unlink(missing_ok=True)
        except Exception:
            pass
