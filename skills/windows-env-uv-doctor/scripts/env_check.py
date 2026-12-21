"""Fast stdlib diagnostic for Python, uv, node, git, GPU, and busy dev ports."""
from __future__ import annotations
import json, shutil, socket, subprocess, sys

PORTS = (3000, 5173, 8000, 8080, 8100)


def run_ver(cmd: list[str]) -> str | None:
    try:
        kw = {"capture_output": True, "text": True, "timeout": 4}
        if sys.platform == "win32":
            kw["creationflags"] = subprocess.CREATE_NO_WINDOW
        res = subprocess.run(cmd, **kw)
        out = (res.stdout or res.stderr or "").strip().splitlines()
        return out[0][:120] if out else None
    except Exception:
        return None


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.25)
        return s.connect_ex(("127.0.0.1", port)) == 0


def main() -> int:
    bins = {}
    for tool, args in [("uv", ["--version"]), ("node", ["--version"]), ("npm", ["--version"]), ("git", ["--version"])]:
        path = shutil.which(tool)
        bins[tool] = {"path": path, "version": run_ver([path, *args]) if path else None}
    nvsmi = shutil.which("nvidia-smi")
    gpu = run_ver([nvsmi, "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader"]) if nvsmi else None
    busy = [p for p in PORTS if port_open(p)]
    print(json.dumps({
        "ok": True,
        "python": {"executable": sys.executable, "version": sys.version.split()[0]},
        "tools": bins,
        "gpu": gpu,
        "busy_ports": busy,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
