"""Start, check, or stop a detached local static HTTP server on 127.0.0.1."""
from __future__ import annotations
import argparse, json, os, signal, socket, subprocess, sys, time, urllib.request
from pathlib import Path


RESERVED_PORTS = {8100, 11434, 63294}


def _try_bind(port: int) -> bool:
    if port in RESERVED_PORTS or port <= 0:
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def pick_free_port(preferred: int = 0) -> int:
    if preferred > 0 and _try_bind(preferred):
        return preferred
    for port in (*range(8080, 8100), *range(5175, 5300)):
        if _try_bind(port):
            return port
    for _ in range(20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])
            if port not in RESERVED_PORTS:
                return port
    raise RuntimeError("No free non-reserved localhost port found")


def wait_http(url: str, timeout: float = 8.0) -> int:
    deadline = time.monotonic() + timeout
    last_err = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                return int(resp.status)
        except Exception as exc:
            last_err = exc
            time.sleep(0.15)
    raise RuntimeError(f"Server did not respond HTTP 200 at {url}: {last_err}")


def kill_pid(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if os.name == "nt":
            res = subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True, text=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return res.returncode == 0
        os.kill(pid, signal.SIGTERM)
        return True
    except Exception:
        return False


def main() -> int:
    p = argparse.ArgumentParser(description="Detached localhost static server")
    p.add_argument("--dir", required=True, help="Directory to serve (e.g. outputs/app)")
    p.add_argument("--port", type=int, default=0, help="Preferred port (0 = auto free)")
    p.add_argument("--pid-file", default="", help="PID file path (default: <dir>/.server.pid)")
    p.add_argument("--stop", action="store_true", help="Stop running server from PID file")
    args = p.parse_args()

    serve_dir = Path(args.dir).resolve()
    pid_file = Path(args.pid_file).resolve() if args.pid_file else serve_dir / ".server.pid"

    if args.stop:
        if not pid_file.is_file():
            print(json.dumps({"ok": True, "stopped": False, "reason": "no pid file"}))
            return 0
        raw = json.loads(pid_file.read_text(encoding="utf-8"))
        pid = int(raw.get("pid", 0))
        ok = kill_pid(pid)
        try:
            pid_file.unlink()
        except OSError:
            pass
        print(json.dumps({"ok": True, "stopped": ok, "pid": pid}))
        return 0

    if not serve_dir.is_dir():
        print(json.dumps({"ok": False, "error": f"Directory not found: {serve_dir}"}), file=sys.stderr)
        return 2

    port = pick_free_port(args.port)
    url = f"http://127.0.0.1:{port}/"
    cmd = [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(serve_dir)]
    kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "cwd": str(serve_dir),
    }
    if os.name == "nt":
        kwargs["creationflags"] = (
            subprocess.DETACHED_PROCESS
            | subprocess.CREATE_NEW_PROCESS_GROUP
            | subprocess.CREATE_NO_WINDOW
        )
    else:
        kwargs["start_new_session"] = True

    proc = subprocess.Popen(cmd, **kwargs)
    try:
        status = wait_http(url, timeout=8.0)
    except Exception as exc:
        kill_pid(proc.pid)
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1

    meta = {
        "pid": proc.pid,
        "port": port,
        "url": url,
        "dir": str(serve_dir),
        "status": status,
        "stop_cmd": f'"{sys.executable}" "{Path(__file__).resolve()}" --dir "{serve_dir}" --stop',
    }
    pid_file.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, **meta}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
