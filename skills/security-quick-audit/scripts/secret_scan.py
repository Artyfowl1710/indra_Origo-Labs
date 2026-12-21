"""Fast stdlib static scan for hardcoded secrets, unsafe exec/eval, shell=True, and SQL concat."""
from __future__ import annotations
import argparse, json, os, re
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".indra-python", "dist", "build", ".cache"}
SCAN_EXTS = {".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".yaml", ".yml", ".env", ".toml", ".sh", ".ps1", ".sql"}
MAX_FILE_BYTES = 512_000

PATTERNS = [
    ("secret_key", re.compile(r"(?i)(?:sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{20,})")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("unsafe_eval_exec", re.compile(r"\b(?:eval|exec)\s*\(")),
    ("unsafe_shell_true", re.compile(r"shell\s*=\s*True")),
    ("unsafe_pickle", re.compile(r"\bpickle\.loads?\s*\(")),
    ("sql_interpolation", re.compile(r"(?i)(?:execute|query)\s*\(\s*f[\"'](?:select|insert|update|delete)\b")),
]


def redact(text: str) -> str:
    return text[:6] + "***" if len(text) > 10 else "***"


def main() -> int:
    p = argparse.ArgumentParser(description="Static security quick audit")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--max-findings", type=int, default=80)
    args = p.parse_args()

    root = Path(args.path).resolve()
    files = [root] if root.is_file() else []
    if root.is_dir():
        for cur, dirs, names in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for n in sorted(names):
                fp = Path(cur) / n
                if fp.suffix.lower() in SCAN_EXTS or n.startswith(".env"):
                    files.append(fp)

    findings = []
    scanned = 0
    for fp in files:
        try:
            if fp.stat().st_size > MAX_FILE_BYTES:
                continue
            text = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        scanned += 1
        rel = fp.name if root.is_file() else str(fp.relative_to(root)).replace("\\", "/")
        for idx, line in enumerate(text.splitlines(), 1):
            if len(findings) >= args.max_findings:
                break
            for rule, pat in PATTERNS:
                if rule in ("unsafe_eval_exec", "unsafe_shell_true", "unsafe_pickle", "sql_interpolation") and fp.suffix.lower() != ".py":
                    continue
                m = pat.search(line)
                if m:
                    sample = redact(m.group(0)) if "key" in rule else m.group(0)[:60]
                    findings.append({"rule": rule, "file": rel, "line": idx, "match": sample})

    print(json.dumps({"ok": True, "files_scanned": scanned, "finding_count": len(findings), "findings": findings}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
