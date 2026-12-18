"""Loopback Playwright daemon client for local desktop browser automation.

When the ``agent-browser`` CLI is unavailable (or resolves only to the uncached
``npx agent-browser`` sentinel) and Node + ``playwright`` are bundled locally,
each task gets a persistent loopback-only Playwright Chromium/Chrome/Edge daemon
via :file:`tools/playwright_browser_daemon.mjs`.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from hermes_cli._subprocess_compat import windows_hide_flags

logger = logging.getLogger(__name__)

_DAEMON_SCRIPT = Path(__file__).resolve().with_name("playwright_browser_daemon.mjs")
_PACKAGE_ROOT = Path(__file__).resolve().parent.parent

_lock = threading.Lock()
_sessions: Dict[str, Dict[str, Any]] = {}


def _resolve_node_exe() -> Optional[str]:
    env_node = os.environ.get("INDRA_NODE_EXE", "").strip()
    if env_node and os.path.isfile(env_node):
        return env_node
    return shutil.which("node")


def _playwright_package_present() -> bool:
    candidates = (
        _PACKAGE_ROOT / "node_modules" / "playwright" / "index.js",
        _PACKAGE_ROOT / "node_modules" / "playwright-core" / "index.js",
    )
    return any(p.is_file() for p in candidates)


def playwright_driver_available() -> bool:
    """True when Node, the bundled Playwright package, and daemon script are present."""
    if os.environ.get("INDRA_BROWSER_DISABLE_PLAYWRIGHT", "").strip() == "1":
        return False
    return _DAEMON_SCRIPT.is_file() and bool(_resolve_node_exe()) and _playwright_package_present()


def _should_run_headless() -> bool:
    raw = os.environ.get("INDRA_BROWSER_HEADLESS", "").strip().lower()
    if raw in {"1", "true", "yes"}:
        return True
    if raw in {"0", "false", "no"}:
        return False
    try:
        from tools import browser_tool_cloud as _cloud
        if _cloud._is_headed_mode():
            return False
    except Exception:
        pass
    # Default to visible browser window on interactive Windows/macOS desktop sessions
    # so users watch Indra inspect and act on pages live like Antigravity.
    if os.name == "nt":
        return False
    return not bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _terminate_entry(entry: Dict[str, Any]) -> None:
    proc = entry.get("proc")
    if proc is None:
        return
    try:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
    except Exception:
        pass
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
    except Exception:
        pass


def _start_daemon(task_id: str) -> Dict[str, Any]:
    node_exe = _resolve_node_exe()
    if not node_exe:
        raise FileNotFoundError("Node.js runtime not found for Playwright browser automation.")
    if not _playwright_package_present():
        raise FileNotFoundError("Bundled Playwright package not found in node_modules.")

    token = secrets.token_hex(32)
    init_line = json.dumps({
        "token": token,
        "headless": _should_run_headless(),
        "parentPid": os.getpid(),
    }) + "\n"

    creationflags = windows_hide_flags() | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = subprocess.Popen(
        [node_exe, str(_DAEMON_SCRIPT)],
        cwd=str(_PACKAGE_ROOT),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(init_line)
    proc.stdin.flush()

    ready_line = proc.stdout.readline().strip()
    if not ready_line:
        stderr_out = (proc.stderr.read() if proc.stderr else "").strip()
        _terminate_entry({"proc": proc})
        raise RuntimeError(stderr_out or "Playwright browser daemon exited before listening.")
    ready = json.loads(ready_line)
    port = int(ready["port"])
    entry = {"proc": proc, "port": port, "token": token, "task_id": task_id}
    return entry


def _get_or_start_daemon(task_id: str) -> Dict[str, Any]:
    with _lock:
        entry = _sessions.get(task_id)
        if entry is not None and entry["proc"].poll() is None:
            return entry
        if entry is not None:
            _sessions.pop(task_id, None)
            _terminate_entry(entry)
    started = _start_daemon(task_id)
    with _lock:
        existing = _sessions.get(task_id)
        if existing is not None and existing["proc"].poll() is None:
            _terminate_entry(started)
            return existing
        _sessions[task_id] = started
        return started


def run_command(task_id: str, command: str, args: Optional[List[str]] = None, timeout: int = 30) -> Dict[str, Any]:
    """Send one command to ``task_id``'s loopback Playwright daemon."""
    if command == "close":
        close_session(task_id)
        return {"success": True, "data": {}}

    try:
        entry = _get_or_start_daemon(task_id)
    except Exception as exc:
        logger.warning("Playwright daemon start failed for task=%s: %s", task_id, exc)
        return {"success": False, "error": str(exc)}

    url = f"http://127.0.0.1:{entry['port']}/cmd"
    payload = json.dumps({"command": command, "args": list(args or [])}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {entry['token']}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=max(5, int(timeout or 30))) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        logger.warning("Playwright browser command %r failed (task=%s): %s", command, task_id, exc)
        with _lock:
            stale = _sessions.pop(task_id, None)
        if stale is not None:
            _terminate_entry(stale)
        return {"success": False, "error": f"Browser command '{command}' failed: {exc}"}


def close_session(task_id: str) -> None:
    """Best-effort close of a single task's Playwright daemon."""
    with _lock:
        entry = _sessions.pop(task_id, None)
    if entry is None:
        return
    try:
        if entry["proc"].poll() is None:
            payload = json.dumps({"command": "close", "args": []}).encode("utf-8")
            req = urllib.request.Request(
                f"http://127.0.0.1:{entry['port']}/cmd",
                data=payload,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {entry['token']}",
                },
            )
            with urllib.request.urlopen(req, timeout=3):
                pass
    except Exception:
        pass
    _terminate_entry(entry)


def close_all_sessions() -> None:
    """Terminate all active Playwright browser daemons."""
    with _lock:
        ids = list(_sessions.keys())
    for tid in ids:
        close_session(tid)
