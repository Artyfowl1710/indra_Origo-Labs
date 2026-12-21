"""Compact repository map: filtered tree, entrypoints, manifests, and test runners."""
from __future__ import annotations
import argparse, json, os
from pathlib import Path

SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", ".indra-python",
    "dist", "build", ".next", ".cache", ".pytest_cache", ".mypy_cache", "coverage",
}
ENTRY_NAMES = {"main.py", "app.py", "server.py", "cli.py", "index.ts", "index.tsx", "index.js", "main.ts", "main.tsx", "manage.py"}
MANIFEST_NAMES = {"pyproject.toml", "requirements.txt", "package.json", "Cargo.toml", "go.mod", "Makefile", "Dockerfile", "docker-compose.yml"}


def main() -> int:
    p = argparse.ArgumentParser(description="Compact repo X-ray")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--max-depth", type=int, default=3)
    p.add_argument("--max-entries", type=int, default=120)
    args = p.parse_args()

    root = Path(args.path).resolve()
    if not root.is_dir():
        print(json.dumps({"ok": False, "error": f"Not a directory: {root}"}))
        return 2

    tree: list[str] = []
    entrypoints: list[str] = []
    manifests: list[str] = []
    tests: list[str] = []
    count = 0
    truncated = False

    for cur, dirs, files in os.walk(root):
        rel_dir = Path(cur).relative_to(root)
        depth = 0 if str(rel_dir) == "." else len(rel_dir.parts)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        if depth >= args.max_depth:
            dirs[:] = []
        for f in sorted(files):
            rel = str((rel_dir / f) if str(rel_dir) != "." else Path(f)).replace("\\", "/")
            if f in ENTRY_NAMES:
                entrypoints.append(rel)
            if f in MANIFEST_NAMES:
                manifests.append(rel)
            if f.startswith("test_") and f.endswith(".py") or f.endswith((".test.ts", ".test.tsx", ".spec.ts")):
                tests.append(rel)
            if count < args.max_entries:
                tree.append(rel)
                count += 1
            else:
                truncated = True

    runners = []
    if (root / "pytest.ini").is_file() or any("pytest" in m for m in manifests):
        runners.append("pytest")
    if (root / "pyproject.toml").is_file():
        txt = (root / "pyproject.toml").read_text(encoding="utf-8", errors="replace").lower()
        if "pytest" in txt and "pytest" not in runners:
            runners.append("pytest")
    if (root / "package.json").is_file():
        runners.append("npm test")
    if any(t.endswith(".py") for t in tests):
        runners.append("python -m unittest")

    print(json.dumps({
        "ok": True,
        "root": str(root),
        "manifests": manifests[:25],
        "entrypoints": entrypoints[:25],
        "test_files_sample": tests[:20],
        "test_runners": runners,
        "tree": tree,
        "truncated": truncated,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
