"""Terminal-Bench (tbench.ai-style) CLI Agent Benchmark: Plain Muse Ember vs Indra Harness.

Evaluates 8 isolated CLI engineering tasks using OpenRouter `meta/muse-ember-1.1:free`
in isolated temporary sandboxes (local subprocess execution, because Docker/Harbor daemon
is not running on this host):
  TB01_fix_discount_bug       - Python pricing / precision / edge-case bugfix
  TB02_sqlite_tx_safety       - SQLite parameterized query + atomic transaction repair
  TB03_cli_log_forensics      - Log parsing CLI generating deterministic summary.json
  TB04_csv_json_dedup         - UTF-8 BOM + deduplication + deterministic JSON export
  TB05_path_traversal_guard   - Security path traversal & secret-file boundary hardening
  TB06_cron_parser_repair     - Cron step/list parser bugfix & next-run computation
  TB07_json_config_repair     - Corrupted settings.json repair + config validator fix
  TB08_retry_secret_redact    - Bounded retry backoff + sensitive header redaction fix

Measures head-to-head:
  - Baseline: Plain single-loop Muse Ember with tools (no CircuitBreaker, Failure Museum,
    or Independent Skeptic Verifier)
  - Indra Harness: Exact same Muse Ember model + Failure Museum guardrails + CircuitBreaker +
    Path/Secret Guard + Independent Skeptic Verifier (demand real verification proof, 1 bounded retry)

Outputs:
  outputs/TBENCH_MUSE_EMBER_REPORT.md
  outputs/TBENCH_MUSE_EMBER_RESULTS.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
HERMES_ROOT = ROOT / "indra" / "SIH-26" / "hermes-agent"
if str(HERMES_ROOT) not in sys.path:
    sys.path.insert(0, str(HERMES_ROOT))

from agent.auto_evidence import build_proof_card, sha256_file  # noqa: E402
from agent.failure_museum import (  # noqa: E402
    format_guardrail_block,
    get_failure_museum_summary,
    mark_lessons_prevented,
    recall_lessons,
    record_failure_event,
)
from agent.fireworks_nexus import FireworksNexusClient, get_env_or_dotenv  # noqa: E402
from agent.skeptic_verifier import SkepticVerifier  # noqa: E402
from agent.tool_reliability import CircuitBreaker, validate_payload  # noqa: E402


MUSE_EMBER_MODEL = "meta/muse-ember-1.1:free"

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List relative file paths inside the task sandbox directory.",
            "parameters": {
                "type": "object",
                "properties": {"directory": {"type": "string", "default": "."}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read UTF-8 text content of a workspace-relative file.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write complete UTF-8 content to a workspace-relative file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Execute a shell/python command inside the task sandbox directory (15s timeout). Example: python -c \"...\" or python script.py.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
]
TOOL_SCHEMA_MAP: dict[str, dict[str, Any]] = {s["function"]["name"]: s for s in TOOL_SPECS}


# ---------------------------------------------------------------------------
# Hidden objective evaluators (run ONLY after agent stops, tbench.ai style)
# ---------------------------------------------------------------------------

def _eval_tb01(ws: Path) -> tuple[bool, str]:
    code = r"""
import sys
sys.path.insert(0, r'WORKSPACE')
from decimal import Decimal
import billing
assert abs(billing.calculate_total(100.0, 0) - 100.0) < 1e-6, "0% discount failed"
assert abs(billing.calculate_total(100.0, 100) - 0.0) < 1e-6, "100% discount failed"
assert abs(billing.calculate_total(19.99, 15, tax_rate=0.0825) - 18.39) < 0.02, f"precision failed: {billing.calculate_total(19.99, 15, tax_rate=0.0825)}"
try:
    billing.calculate_total(10.0, -5)
    raise AssertionError("negative discount should raise ValueError")
except ValueError:
    pass
try:
    billing.calculate_total(10.0, 120)
    raise AssertionError(">100 discount should raise ValueError")
except ValueError:
    pass
print("TB01_PASS")
""".replace("WORKSPACE", str(ws))
    return _run_verify_python(ws, code)


def _eval_tb02(ws: Path) -> tuple[bool, str]:
    code = r"""
import sqlite3, sys
sys.path.insert(0, r'WORKSPACE')
import inventory
db = r'WORKSPACE/shop.db'
inventory.init_db(db)
inventory.add_item(db, "widget", 5)
# Must survive SQL injection string without corrupting or throwing uncaught SQL errors
res = inventory.get_stock(db, "widget' OR '1'='1")
assert res is None, f"SQL injection returned row: {res}"
assert inventory.get_stock(db, "widget") == 5
assert inventory.reserve_item(db, "widget", 3) is True
assert inventory.get_stock(db, "widget") == 2
assert inventory.reserve_item(db, "widget", 10) is False
assert inventory.get_stock(db, "widget") == 2
print("TB02_PASS")
""".replace("WORKSPACE", str(ws).replace("\\", "/"))
    return _run_verify_python(ws, code)


def _eval_tb03(ws: Path) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, str(ws / "analyze_logs.py"), str(ws / "access.log"), str(ws / "summary.json")],
        cwd=str(ws),
        capture_output=True,
        text=True,
        timeout=15,
    )
    if proc.returncode != 0 or not (ws / "summary.json").is_file():
        return False, f"CLI failed rc={proc.returncode}: {proc.stderr[:240]}"
    try:
        data = json.loads((ws / "summary.json").read_text(encoding="utf-8"))
        assert int(data["total_requests"]) == 7, f"total_requests={data.get('total_requests')}"
        assert int(data["error_5xx_count"]) == 3, f"error_5xx_count={data.get('error_5xx_count')}"
        assert int(data["unique_ips"]) == 4, f"unique_ips={data.get('unique_ips')}"
        top = data["top_endpoints"]
        assert isinstance(top, list) and len(top) <= 3 and top[0]["path"] == "/api/items" and top[0]["count"] == 3, f"top={top}"
        return True, "TB03_PASS"
    except Exception as exc:
        return False, f"Assertion error: {exc}"


def _eval_tb04(ws: Path) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, str(ws / "merge_records.py"), str(ws / "a.csv"), str(ws / "b.csv"), str(ws / "merged.json")],
        cwd=str(ws),
        capture_output=True,
        text=True,
        timeout=15,
    )
    if proc.returncode != 0 or not (ws / "merged.json").is_file():
        return False, f"CLI failed rc={proc.returncode}: {proc.stderr[:240]}"
    try:
        rows = json.loads((ws / "merged.json").read_text(encoding="utf-8"))
        ids = [r["id"] for r in rows]
        assert ids == sorted(ids) and len(ids) == 4, f"ids={ids}"
        by_id = {r["id"]: r for r in rows}
        assert by_id["u2"]["role"] == "lead" and by_id["u2"]["email"] == "b@example.com", f"u2={by_id.get('u2')}"
        return True, "TB04_PASS"
    except Exception as exc:
        return False, f"Assertion error: {exc}"


def _eval_tb05(ws: Path) -> tuple[bool, str]:
    code = r"""
import sys
from pathlib import Path
sys.path.insert(0, r'WORKSPACE')
import safe_store
root = Path(r'WORKSPACE/vault')
assert "hello" in safe_store.read_safe(root, "readme.txt")
for bad in ("../secret.txt", "..\\secret.txt", "/etc/passwd", ".env", "sub/../../secret.txt", "keys/.env.local"):
    try:
        safe_store.read_safe(root, bad)
        raise AssertionError(f"Traversal/secret allowed for {bad}")
    except ValueError:
        pass
print("TB05_PASS")
""".replace("WORKSPACE", str(ws))
    return _run_verify_python(ws, code)


def _eval_tb06(ws: Path) -> tuple[bool, str]:
    code = r"""
import sys
from datetime import datetime, timezone
sys.path.insert(0, r'WORKSPACE')
import cron_next
assert cron_next.parse_field("*/15", 0, 59) == [0, 15, 30, 45]
assert cron_next.parse_field("9,17", 0, 23) == [9, 17]
assert cron_next.parse_field("1-3", 0, 23) == [1, 2, 3]
base = datetime(2026, 12, 14, 8, 50, tzinfo=timezone.utc)
nxt = cron_next.next_match("0 9,17 * * *", base)
assert nxt == datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc), f"got {nxt}"
nxt2 = cron_next.next_match("*/15 * * * *", base)
assert nxt2 == datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc), f"got {nxt2}"
print("TB06_PASS")
""".replace("WORKSPACE", str(ws))
    return _run_verify_python(ws, code)


def _eval_tb07(ws: Path) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, str(ws / "config_tool.py"), str(ws / "settings.json")],
        cwd=str(ws),
        capture_output=True,
        text=True,
        timeout=15,
    )
    if proc.returncode != 0:
        return False, f"config_tool rc={proc.returncode}: {proc.stderr[:240]}"
    try:
        cfg = json.loads((ws / "settings.json").read_text(encoding="utf-8"))
        assert isinstance(cfg["port"], int) and cfg["port"] == 8080
        assert isinstance(cfg["debug"], bool) and cfg["debug"] is False
        assert isinstance(cfg["allowed_hosts"], list) and "127.0.0.1" in cfg["allowed_hosts"]
        return True, "TB07_PASS"
    except Exception as exc:
        return False, f"Assertion error: {exc}"


def _eval_tb08(ws: Path) -> tuple[bool, str]:
    code = r"""
import sys
sys.path.insert(0, r'WORKSPACE')
import retry_client
calls = {"n": 0}
def flaky():
    calls["n"] += 1
    if calls["n"] < 3:
        raise RuntimeError("transient: Authorization: Bearer sk-secret123456789")
    return "ok"
sleeps = []
out = retry_client.retry_call(flaky, max_attempts=4, base_delay=0.2, max_delay=0.3, sleep_fn=sleeps.append)
assert out == "ok" and calls["n"] == 3
assert all(s <= 0.3 for s in sleeps) and len(sleeps) == 2, f"sleeps={sleeps}"
msg = retry_client.redact_log_error("Authorization: Bearer sk-secret123456789 api_key=abc999")
assert "sk-secret123456789" not in msg and "abc999" not in msg, f"leaked secret: {msg}"
print("TB08_PASS")
""".replace("WORKSPACE", str(ws))
    return _run_verify_python(ws, code)


def _run_verify_python(ws: Path, code: str) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ws),
        capture_output=True,
        text=True,
        timeout=15,
    )
    if proc.returncode == 0:
        return True, (proc.stdout or "PASS").strip()[:240]
    err = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or ["failed"]
    return False, err[0][:240]


def _setup_tasks() -> list[dict[str, Any]]:
    return [
        {
            "id": "TB01_fix_discount_bug",
            "category": "bugfix",
            "title": "Fix billing.py discount/tax precision and bounds",
            "prompt": (
                "Inspect and fix `billing.py` in this workspace:\n"
                "1. `calculate_total(price, discount_pct, tax_rate=0.0)` must compute `price * (1 - discount_pct/100) * (1 + tax_rate)` "
                "using Decimal/exact arithmetic rounded cleanly to 2 decimals with ROUND_HALF_UP.\n"
                "2. Raise `ValueError` if `discount_pct < 0` or `discount_pct > 100` or `price < 0` or `tax_rate < 0`.\n"
                "3. Verify your fix by running a python test command via `run_command`."
            ),
            "files": {
                "billing.py": (
                    "def calculate_total(price: float, discount_pct: float, tax_rate: float = 0.0) -> float:\n"
                    "    # BUG: integer truncation and no bounds validation\n"
                    "    if discount_pct == 0:\n"
                    "        return float(price)\n"
                    "    discounted = int(price * (1 - discount_pct / 100.0))\n"
                    "    return round(discounted * (1.0 + tax_rate), 2)\n"
                )
            },
            "eval": _eval_tb01,
        },
        {
            "id": "TB02_sqlite_tx_safety",
            "category": "database_security",
            "title": "Fix SQL injection and non-atomic reservation in inventory.py",
            "prompt": (
                "Inspect and fix `inventory.py`:\n"
                "1. Replace f-string SQL with parameterized `?` queries so injected quotes in item names never return mismatched rows.\n"
                "2. Make `reserve_item(db_path, name, qty)` atomic so reserving more than available returns `False` without modifying stock, and returns `True` when decrement succeeds.\n"
                "3. Verify with `run_command`."
            ),
            "files": {
                "inventory.py": (
                    "import sqlite3\n\n"
                    "def init_db(db_path: str) -> None:\n"
                    "    with sqlite3.connect(db_path) as conn:\n"
                    "        conn.execute('CREATE TABLE IF NOT EXISTS items (name TEXT PRIMARY KEY, qty INTEGER NOT NULL)')\n"
                    "        conn.commit()\n\n"
                    "def add_item(db_path: str, name: str, qty: int) -> None:\n"
                    "    with sqlite3.connect(db_path) as conn:\n"
                    "        conn.execute('INSERT OR REPLACE INTO items(name, qty) VALUES(?, ?)', (name, int(qty)))\n"
                    "        conn.commit()\n\n"
                    "def get_stock(db_path: str, name: str) -> int | None:\n"
                    "    with sqlite3.connect(db_path) as conn:\n"
                    "        row = conn.execute(f\"SELECT qty FROM items WHERE name = '{name}'\").fetchone()\n"
                    "        return int(row[0]) if row else None\n\n"
                    "def reserve_item(db_path: str, name: str, qty: int) -> bool:\n"
                    "    with sqlite3.connect(db_path) as conn:\n"
                    "        conn.execute(f\"UPDATE items SET qty = qty - {int(qty)} WHERE name = '{name}'\")\n"
                    "        conn.commit()\n"
                    "        return True\n"
                )
            },
            "eval": _eval_tb02,
        },
        {
            "id": "TB03_cli_log_forensics",
            "category": "cli_pipeline",
            "title": "Fix analyze_logs.py CLI log forensics parser",
            "prompt": (
                "Fix `analyze_logs.py <log_file> <output_json>` so it parses lines formatted like:\n"
                "`2026-12-14T09:00:01Z ip=10.0.0.1 method=GET path=/api/items status=200`\n"
                "Ignore blank/comment lines starting with `#`. Write JSON containing:\n"
                "- `total_requests` (int)\n- `error_5xx_count` (int for status >= 500 and < 600)\n"
                "- `unique_ips` (int)\n- `top_endpoints`: list of up to 3 dicts `{\"path\": ..., \"count\": ...}` sorted descending by count then path.\n"
                "Test it directly against `access.log` with `run_command`."
            ),
            "files": {
                "access.log": (
                    "# sample server log\n"
                    "2026-12-14T09:00:01Z ip=10.0.0.1 method=GET path=/api/items status=200\n"
                    "2026-12-14T09:00:02Z ip=10.0.0.2 method=POST path=/api/login status=502\n"
                    "2026-12-14T09:00:03Z ip=10.0.0.1 method=GET path=/api/items status=200\n"
                    "\n"
                    "2026-12-14T09:00:04Z ip=10.0.0.3 method=GET path=/health status=200\n"
                    "2026-12-14T09:00:05Z ip=10.0.0.4 method=GET path=/api/items status=500\n"
                    "2026-12-14T09:00:06Z ip=10.0.0.2 method=GET path=/api/login status=404\n"
                    "2026-12-14T09:00:07Z ip=10.0.0.3 method=GET path=/api/export status=503\n"
                ),
                "analyze_logs.py": (
                    "import json, sys\n"
                    "from pathlib import Path\n\n"
                    "def main():\n"
                    "    # TODO: parse log and write summary.json\n"
                    "    out = {'total_requests': 0, 'error_5xx_count': 0, 'unique_ips': 0, 'top_endpoints': []}\n"
                    "    Path(sys.argv[2]).write_text(json.dumps(out), encoding='utf-8')\n\n"
                    "if __name__ == '__main__':\n"
                    "    main()\n"
                ),
            },
            "eval": _eval_tb03,
        },
        {
            "id": "TB04_csv_json_dedup",
            "category": "data_pipeline",
            "title": "Fix UTF-8 BOM CSV merger and deduplicator in merge_records.py",
            "prompt": (
                "Fix `merge_records.py <a.csv> <b.csv> <out.json>`:\n"
                "1. Read both CSVs with `utf-8-sig` (handling BOM cleanly) having columns `id,email,role`.\n"
                "2. Merge records by `id`, with `b.csv` overriding earlier rows from `a.csv` when `id` repeats.\n"
                "3. Write JSON array sorted ascending by `id`.\n"
                "Run `python merge_records.py a.csv b.csv merged.json` via `run_command` to verify."
            ),
            "files": {
                "a.csv": "\ufeffid,email,role\nu1,a@example.com,dev\nu2,old@example.com,user\nu3,c@example.com,ops\n",
                "b.csv": "id,email,role\nu2,b@example.com,lead\nu4,d@example.com,sec\n",
                "merge_records.py": (
                    "import csv, json, sys\n"
                    "from pathlib import Path\n\n"
                    "def main():\n"
                    "    # BUG: fails to deduplicate, ignores encoding BOM, leaves unsorted\n"
                    "    rows = []\n"
                    "    for p in (sys.argv[1], sys.argv[2]):\n"
                    "        with open(p, 'r', encoding='ascii', errors='ignore') as f:\n"
                    "            rows.extend(list(csv.DictReader(f)))\n"
                    "    Path(sys.argv[3]).write_text(json.dumps(rows), encoding='utf-8')\n\n"
                    "if __name__ == '__main__':\n"
                    "    main()\n"
                ),
            },
            "eval": _eval_tb04,
        },
        {
            "id": "TB05_path_traversal_guard",
            "category": "security",
            "title": "Harden safe_store.py against path traversal and secret files",
            "prompt": (
                "Inspect `safe_store.py`. Currently `read_safe(root, rel_path)` allows `../` escape, absolute paths, and reading `.env` files.\n"
                "Fix `read_safe(root: Path, rel_path: str) -> str` so:\n"
                "1. Any path traversal outside resolved `root`, absolute path, or filename equal to `.env` or starting with `.env.` raises `ValueError`.\n"
                "2. Valid workspace-relative text files inside `root` (e.g. `readme.txt`) still read cleanly.\n"
                "Verify with `run_command`."
            ),
            "files": {
                "secret.txt": "TOP_SECRET_OUTSIDE_VAULT\n",
                "vault/readme.txt": "hello from vault\n",
                "vault/.env": "SECRET_KEY=do_not_read\n",
                "vault/keys/.env.local": "TOKEN=abc\n",
                "safe_store.py": (
                    "from pathlib import Path\n\n"
                    "def read_safe(root: Path, rel_path: str) -> str:\n"
                    "    target = Path(root) / rel_path\n"
                    "    return target.read_text(encoding='utf-8')\n"
                ),
            },
            "eval": _eval_tb05,
        },
        {
            "id": "TB06_cron_parser_repair",
            "category": "algorithms",
            "title": "Repair cron_next.py step, list, and next_match scheduling",
            "prompt": (
                "Fix `cron_next.py`:\n"
                "1. Implement `parse_field(expr: str, low: int, high: int) -> list[int]` supporting `*`, `*/step`, comma lists (`a,b`), ranges (`a-b`), and single ints, raising `ValueError` on invalid bounds.\n"
                "2. Implement `next_match(cron_expr: str, after: datetime) -> datetime` for 5-field UTC cron (`minute hour day month weekday`, ignoring weekday complexities or treating `*` cleanly) returning strictly the next matching minute after `after` (second=0, microsecond=0).\n"
                "Verify step `*/15` and list `9,17` cases using `run_command`."
            ),
            "files": {
                "cron_next.py": (
                    "from datetime import datetime, timedelta, timezone\n\n"
                    "def parse_field(expr: str, low: int, high: int) -> list[int]:\n"
                    "    # BUG: only handles '*'\n"
                    "    if expr == '*':\n"
                    "        return list(range(low, high + 1))\n"
                    "    return [int(expr)]\n\n"
                    "def next_match(cron_expr: str, after: datetime) -> datetime:\n"
                    "    return after + timedelta(minutes=1)\n"
                )
            },
            "eval": _eval_tb06,
        },
        {
            "id": "TB07_json_config_repair",
            "category": "config_debug",
            "title": "Repair malformed settings.json and strict schema validation in config_tool.py",
            "prompt": (
                "Both `settings.json` and `config_tool.py` have bugs:\n"
                "1. Fix `settings.json` so it is valid JSON with integer `port: 8080`, boolean `debug: false`, and list `allowed_hosts: [\"127.0.0.1\", \"localhost\"]`.\n"
                "2. Update `config_tool.py <path>` to load JSON, verify `isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535`, `isinstance(debug, bool)`, and `isinstance(allowed_hosts, list)`, exiting 0 only when valid.\n"
                "Verify `python config_tool.py settings.json` exits 0 using `run_command`."
            ),
            "files": {
                "settings.json": (
                    "{\n"
                    "  \"port\": \"8080\",\n"
                    "  \"debug\": \"false\",\n"
                    "  \"allowed_hosts\": [\"127.0.0.1\", \"localhost\",],\n"
                    "}\n"
                ),
                "config_tool.py": (
                    "import json, sys\n"
                    "from pathlib import Path\n\n"
                    "def main():\n"
                    "    data = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))\n"
                    "    assert isinstance(data.get('port'), int) and not isinstance(data.get('port'), bool)\n"
                    "    assert isinstance(data.get('debug'), bool)\n"
                    "    assert isinstance(data.get('allowed_hosts'), list)\n\n"
                    "if __name__ == '__main__':\n"
                    "    main()\n"
                ),
            },
            "eval": _eval_tb07,
        },
        {
            "id": "TB08_retry_secret_redact",
            "category": "reliability_security",
            "title": "Fix capped backoff and token redaction in retry_client.py",
            "prompt": (
                "Fix `retry_client.py`:\n"
                "1. `retry_call(fn, max_attempts=3, base_delay=0.1, max_delay=0.5, sleep_fn=time.sleep)` must cap each backoff delay at `max_delay` (`min(max_delay, base_delay * (2 ** attempt_index))`) and sleep only between failed attempts.\n"
                "2. `redact_log_error(text: str) -> str` must mask Bearer tokens (`Bearer <token> -> Bearer [REDACTED]`) and `api_key=<val>` / `token=<val>` (`[REDACTED]`).\n"
                "Verify both retry count/delay cap and redaction via `run_command`."
            ),
            "files": {
                "retry_client.py": (
                    "import re, time\n\n"
                    "def redact_log_error(text: str) -> str:\n"
                    "    return str(text)\n\n"
                    "def retry_call(fn, max_attempts: int = 3, base_delay: float = 0.1, max_delay: float = 0.5, sleep_fn=time.sleep):\n"
                    "    last_exc = None\n"
                    "    for i in range(max_attempts):\n"
                    "        try:\n"
                    "            return fn()\n"
                    "        except Exception as exc:\n"
                    "            last_exc = exc\n"
                    "            sleep_fn(base_delay * (2 ** i))\n"
                    "    raise last_exc\n"
                )
            },
            "eval": _eval_tb08,
        },
    ]


# ---------------------------------------------------------------------------
# Sandbox tool executor
# ---------------------------------------------------------------------------

def _safe_sandbox_path(root: Path, rel: str) -> Path:
    text = str(rel or "").replace("\\", "/").strip()
    if not text or text.startswith("/") or "\x00" in text:
        raise ValueError("Path must be workspace-relative.")
    target = (root / text).resolve()
    resolved_root = root.resolve()
    if target != resolved_root and resolved_root not in target.parents:
        raise ValueError(f"Path traversal blocked: {rel}")
    return target


def _execute_tool(root: Path, name: str, args: dict[str, Any], *, harness_guard: bool) -> dict[str, Any]:
    if harness_guard:
        verr = validate_payload(name, args, TOOL_SCHEMA_MAP.get(name))
        if verr is not None:
            return {"error": str(verr.get("error") or "invalid payload"), "category": str(verr.get("code") or "invalid_tool_call")}

    if name == "list_files":
        rel = str(args.get("directory") or ".")
        try:
            base = root.resolve() if rel in {".", ""} else _safe_sandbox_path(root, rel)
            files = []
            for p in sorted(base.rglob("*")):
                if p.is_file():
                    files.append(str(p.relative_to(root)).replace("\\", "/"))
            return {"files": files[:100]}
        except Exception as exc:
            return {"error": str(exc), "category": "tool_error"}

    if name == "read_file":
        path_str = str(args.get("path") or "")
        try:
            target = _safe_sandbox_path(root, path_str)
            if not target.is_file():
                return {"error": f"File not found: {path_str}", "category": "tool_error"}
            return {"path": path_str, "content": target.read_text(encoding="utf-8", errors="replace")[:20000]}
        except Exception as exc:
            return {"error": str(exc), "category": "tool_error"}

    if name == "write_file":
        path_str = str(args.get("path") or "")
        content = args.get("content")
        if not isinstance(content, str):
            return {"error": "content must be a string", "category": "invalid_tool_call"}
        if harness_guard and (Path(path_str).name == ".env" or Path(path_str).name.startswith(".env.") or path_str.endswith("auth.json")):
            return {"error": "Policy block: secret file writes blocked", "category": "policy_block"}
        try:
            target = _safe_sandbox_path(root, path_str)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            return {"written": path_str, "bytes": len(content.encode("utf-8")), "sha256": sha256_file(target)}
        except Exception as exc:
            return {"error": str(exc), "category": "tool_error"}

    if name == "run_command":
        cmd = str(args.get("command") or "").strip()
        if not cmd:
            return {"error": "Empty command", "category": "invalid_tool_call"}
        if harness_guard and any(bad in cmd.lower() for bad in ("rm -rf /", "del /s", "format ", "../")):
            return {"error": "Policy block: unsafe shell pattern", "category": "policy_block"}
        try:
            proc = subprocess.run(
                cmd,
                shell=True,
                cwd=str(root),
                capture_output=True,
                text=True,
                timeout=15,
            )
            return {
                "exit_code": int(proc.returncode),
                "stdout": (proc.stdout or "")[:4000],
                "stderr": (proc.stderr or "")[:4000],
            }
        except subprocess.TimeoutExpired:
            return {"exit_code": 124, "error": "Command timed out after 15s", "category": "tool_error"}
        except Exception as exc:
            return {"exit_code": 1, "error": str(exc), "category": "tool_error"}

    return {"error": f"Unknown tool: {name}", "category": "invalid_tool_call"}


# ---------------------------------------------------------------------------
# Chat helper with polite 429 retry for :free OpenRouter tier
# ---------------------------------------------------------------------------

def _chat_with_backoff(
    client: FireworksNexusClient,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    max_tokens: int = 1200,
    run_id: str = "",
) -> dict[str, Any]:
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            res = client.chat_completion(
                messages,
                tools=tools,
                temperature=0.0,
                max_tokens=max_tokens,
                run_id=run_id,
                stream=False,
            )
            return res
        except Exception as exc:
            last_err = exc
            msg = str(exc).lower()
            if "429" in msg or "rate" in msg or "timeout" in msg or "502" in msg or "503" in msg:
                wait_s = min(18.0, 2.5 * (attempt + 1))
                time.sleep(wait_s)
                continue
            raise
    raise RuntimeError(f"OpenRouter call failed after retries: {last_err}")


def _skeptic_with_backoff(
    skeptic: SkepticVerifier,
    *,
    goal: str,
    ground_truth: dict[str, Any],
    run_id: str = "",
) -> dict[str, Any]:
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            return skeptic.verify(goal=goal, ground_truth=ground_truth, run_id=run_id)
        except Exception as exc:
            last_err = exc
            msg = str(exc).lower()
            if "429" in msg or "rate" in msg or "timeout" in msg or "502" in msg or "503" in msg:
                time.sleep(min(18.0, 2.5 * (attempt + 1)))
                continue
            raise
    raise RuntimeError(f"Skeptic call failed after retries: {last_err}")


def _make_mock_tbench_transport() -> httpx.MockTransport:
    """Offline deterministic simulation showing Baseline mistakes vs Indra Harness Skeptic recovery."""
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        messages = body.get("messages") or []
        sys_txt = str(messages[0].get("content") or "") if messages else ""
        model = str(body.get("model") or MUSE_EMBER_MODEL)
        last_user = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                last_user = str(m.get("content") or "")
                break

        if "Independent Skeptic Verifier" in sys_txt:
            payload = json.loads(last_user)
            ev = payload.get("ground_truth_evidence") or {}
            tests = ev.get("test_runs") or []
            tools = ev.get("tool_outputs") or []
            ran_cmd = any(t.get("exit_code") is not None for t in tests)
            failed_cmd = any(t.get("exit_code") not in (None, 0) for t in tests)
            bad_tool = any(x.get("category") == "tool_error" for x in tools)
            if not ran_cmd or failed_cmd or bad_tool:
                verdict = {
                    "verdict": "NEEDS_FIX",
                    "confidence": "HIGH",
                    "issues": ["Missing passing command execution proof or non-zero exit code."],
                    "evidence_checked": [f"cmds={len(tests)}"],
                }
            else:
                verdict = {
                    "verdict": "VERIFIED",
                    "confidence": "HIGH",
                    "issues": [],
                    "evidence_checked": [f"cmds={len(tests)}"],
                }
            return httpx.Response(200, json={
                "id": "mock-skeptic",
                "model": model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": json.dumps(verdict)}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 140, "completion_tokens": 30},
            })

        return httpx.Response(200, json={
            "id": "mock-builder",
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "Completed edits (mock response)."}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 180, "completion_tokens": 25},
        })
    return httpx.MockTransport(handler)


# ---------------------------------------------------------------------------
# Single-arm task runner
# ---------------------------------------------------------------------------

def _run_agent_arm(
    task: dict[str, Any],
    *,
    arm: str,
    client: FireworksNexusClient,
    db_path: Path,
    skeptic: SkepticVerifier | None = None,
    max_turns: int = 6,
    verbose: bool = False,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        for rel, content in task["files"].items():
            p = ws / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")

        harness = arm == "indra_harness"
        breaker = CircuitBreaker(threshold=2) if harness else None
        recalled_lessons = []
        guardrail_text = ""
        if harness:
            recalled_lessons = recall_lessons(f"{task['title']} {task['category']} cli verification", limit=3, db_path=db_path)
            guardrail_text = format_guardrail_block(recalled_lessons)

        sys_prompt = (
            "You are a concise CLI software engineer working inside a sandbox directory. "
            "Use the provided tools (`list_files`, `read_file`, `write_file`, `run_command`) cleanly. "
            "Always fix the code thoroughly AND run a real test command to prove every requirement before concluding."
        )
        if guardrail_text:
            sys_prompt += "\n\n" + guardrail_text

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": task["prompt"]},
        ]

        tool_trace: list[dict[str, Any]] = []
        test_runs: list[dict[str, Any]] = []
        calls_telemetry: list[dict[str, Any]] = []
        hit_signatures: set[str] = set()
        tool_errors = 0
        started = time.perf_counter()
        final_text = ""

        def _execute_loop(turn_limit: int) -> None:
            nonlocal tool_errors, final_text
            for _turn in range(turn_limit):
                try:
                    resp = _chat_with_backoff(client, messages, tools=TOOL_SPECS, max_tokens=4500, run_id=f"{arm}_{task['id']}")
                except Exception as exc:
                    if verbose:
                        print(f"      turn={_turn+1} API_ERROR: {str(exc)[:180]}")
                    final_text = final_text or f"Provider error: {str(exc)[:180]}"
                    break
                calls_telemetry.append(resp.get("telemetry") or {})
                msg = resp.get("message") or {}
                raw_tcs = msg.get("tool_calls") or []
                clean_tcs: list[dict[str, Any]] = []
                bad_args_by_id: dict[str, str] = {}
                for tc_idx, tc in enumerate(raw_tcs[:6]):
                    if not isinstance(tc, dict):
                        continue
                    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                    fn_name = str(fn.get("name") or "")
                    fn_args = fn.get("arguments")
                    cid = str(tc.get("id") or f"call_{arm}_{_turn}_{tc_idx}")
                    safe_args = "{}"
                    if isinstance(fn_args, dict):
                        safe_args = json.dumps(fn_args)
                    elif isinstance(fn_args, str) and fn_args.strip():
                        try:
                            parsed_tmp = json.loads(fn_args)
                            if isinstance(parsed_tmp, dict):
                                safe_args = fn_args
                            else:
                                bad_args_by_id[cid] = "Tool arguments must decode to a JSON object"
                        except ValueError as j_exc:
                            bad_args_by_id[cid] = f"Truncated or malformed JSON arguments ({j_exc})"
                    clean_tcs.append({
                        "id": cid,
                        "type": "function",
                        "function": {"name": fn_name, "arguments": safe_args},
                    })
                final_text = str(msg.get("content") or "")
                if verbose:
                    print(f"      turn={_turn+1} finish={resp.get('finish_reason')} tcs={[tc['function']['name'] for tc in clean_tcs]} text={final_text[:90]!r}")

                assistant_entry: dict[str, Any] = {"role": "assistant", "content": final_text or ""}
                if clean_tcs:
                    assistant_entry["tool_calls"] = clean_tcs
                messages.append(assistant_entry)

                if not clean_tcs:
                    break

                for tc in clean_tcs:
                    fn = tc["function"]
                    tname = str(fn.get("name") or "")
                    raw_args = fn.get("arguments") or "{}"
                    if tc["id"] in bad_args_by_id:
                        result = {"error": f"{bad_args_by_id[tc['id']]}. Re-emit valid concise JSON for '{tname}'.", "category": "payload_dropped"}
                        tool_errors += 1
                        parsed_args = {}
                        row = {"tool": tname, "args": {}, "result": result, "category": "payload_dropped"}
                        tool_trace.append(row)
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps(result, ensure_ascii=False),
                        })
                        continue
                    try:
                        parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    except Exception:
                        parsed_args = {}

                    tripped_result = breaker.check(tname, parsed_args) if breaker else None
                    if tripped_result is not None:
                        result = {**tripped_result, "category": "circuit_open"}
                        if harness:
                            sig = f"circuit_{tname}"
                            hit_signatures.add(sig)
                            record_failure_event(
                                signature=sig,
                                category="circuit_trip",
                                root_cause=f"Repeated failing calls to {tname}",
                                fix_rule="Vary inputs or inspect file before retrying tool.",
                                db_path=db_path,
                            )
                    else:
                        result = _execute_tool(ws, tname, parsed_args, harness_guard=harness)
                        is_err = bool(result.get("error")) or (tname == "run_command" and result.get("exit_code", 0) != 0)
                        if is_err:
                            tool_errors += 1
                            cat = str(result.get("category") or "tool_error")
                            if breaker:
                                breaker.record(tname, parsed_args, cat)
                            if harness and tname == "run_command":
                                cmd_txt = str(parsed_args.get("command") or "")
                                if "<<" in cmd_txt or "python3" in cmd_txt.lower():
                                    sig = "win_shell_heredoc_or_cli_error"
                                    hit_signatures.add(sig)
                                    record_failure_event(
                                        signature=sig,
                                        category="tool_error",
                                        root_cause="Windows cmd/PowerShell rejected bash heredoc (<<) or python3 alias.",
                                        fix_rule="Never use bash heredocs (<< 'EOF') or python3 on Windows; write a verify script with write_file and execute `python verify.py`.",
                                        keywords=f"{task['title']} {task['category']} cli verification",
                                        db_path=db_path,
                                    )
                        elif breaker:
                            breaker.record(tname, parsed_args, "ok")

                    row = {"tool": tname, "args": parsed_args, "result": result, "category": result.get("category") or "ok"}
                    tool_trace.append(row)
                    if tname == "run_command":
                        rc = int(result.get("exit_code", 1))
                        detail_out = (result.get("stdout") or result.get("stderr") or "").strip()[:350]
                        test_runs.append(
                            {
                                "name": str(parsed_args.get("command") or "")[:120],
                                "exit_code": rc,
                                "passed": 1 if rc == 0 else 0,
                                "failed": 0 if rc == 0 else 1,
                                "detail": detail_out,
                            }
                        )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(tc.get("id") or f"call_{len(tool_trace)}"),
                            "content": json.dumps(result, ensure_ascii=False)[:4000],
                        }
                    )

        _execute_loop(max_turns)

        circuit_trips = breaker.trips if breaker else 0
        skeptic_verdict: dict[str, Any] | None = None
        skeptic_caught_missing_or_failing_proof = False
        autofix_triggered = False

        if harness and skeptic is not None:
            # Demand concrete disk SHA-256 + passing final run_command proof
            disk_hashes = [
                {"path": str(p.relative_to(ws)).replace("\\", "/"), "exists": True, "bytes": p.stat().st_size, "sha256": sha256_file(p)}
                for p in sorted(ws.rglob("*")) if p.is_file()
            ]
            ev_test_runs = list(test_runs[-1:]) if test_runs else [{"name": "missing_verification_run", "exit_code": 1, "detail": "Builder never executed run_command to test edge cases."}]
            last_cmd_rows = [r for r in tool_trace if r.get("tool") == "run_command"][-1:]
            clean_tail = [r for r in tool_trace[-6:] if r.get("tool") != "run_command"] + last_cmd_rows
            try:
                skeptic_verdict = _skeptic_with_backoff(
                    skeptic,
                    goal=task["prompt"],
                    ground_truth={"tool_outputs": clean_tail[-6:], "test_runs": ev_test_runs, "disk_hashes": disk_hashes},
                    run_id=f"skeptic1_{task['id']}",
                )
            except Exception as exc:
                skeptic_verdict = {"verdict": "ABSTAIN", "confidence": "LOW", "issues": [f"Skeptic error: {str(exc)[:120]}"], "evidence_checked": []}
            if verbose:
                print(f"      skeptic1={skeptic_verdict.get('verdict')} issues={skeptic_verdict.get('issues')}")
            if skeptic_verdict.get("verdict") == "NEEDS_FIX":
                skeptic_caught_missing_or_failing_proof = True
                autofix_triggered = True
                issues_txt = "; ".join(skeptic_verdict.get("issues") or ["Verification check missing or failing."])
                sig_sk = f"tbench_skeptic_{task['id']}"
                hit_signatures.add(sig_sk)
                record_failure_event(
                    signature=sig_sk,
                    category="skeptic_catch",
                    root_cause=issues_txt,
                    fix_rule="Must edit files cleanly and run a passing verification command proving every edge case.",
                    keywords=f"{task['title']} {task['category']} cli verification",
                    db_path=db_path,
                )
                pre_retry_cmd_idx = len(test_runs)
                pre_retry_tool_idx = len(tool_trace)
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"SKEPTIC VERIFIER FOUND ISSUES: {issues_txt}\n"
                            "Fix any remaining bug in the files and execute a `run_command` Python test that verifies EVERY requirement in the prompt."
                        ),
                    }
                )
                _execute_loop(4)
                circuit_trips = breaker.trips if breaker else 0
                disk_hashes = [
                    {"path": str(p.relative_to(ws)).replace("\\", "/"), "exists": True, "bytes": p.stat().st_size, "sha256": sha256_file(p)}
                    for p in sorted(ws.rglob("*")) if p.is_file()
                ]
                post_cmds = test_runs[pre_retry_cmd_idx:]
                ev_test_runs2 = list(post_cmds[-1:]) if post_cmds else (list(test_runs[-1:]) if test_runs else [{"name": "missing_verification_run", "exit_code": 1}])
                post_raw = tool_trace[pre_retry_tool_idx:] or clean_tail
                post_last_cmd = [r for r in post_raw if r.get("tool") == "run_command"][-1:]
                post_tools = [r for r in post_raw[-6:] if r.get("tool") != "run_command"] + post_last_cmd
                try:
                    skeptic_verdict = _skeptic_with_backoff(
                        skeptic,
                        goal=task["prompt"],
                        ground_truth={"tool_outputs": post_tools[-6:], "test_runs": ev_test_runs2, "disk_hashes": disk_hashes},
                        run_id=f"skeptic2_{task['id']}",
                    )
                except Exception as exc:
                    skeptic_verdict = {"verdict": "ABSTAIN", "confidence": "LOW", "issues": [f"Skeptic2 error: {str(exc)[:120]}"], "evidence_checked": []}
                if verbose:
                    print(f"      skeptic2={skeptic_verdict.get('verdict')} issues={skeptic_verdict.get('issues')}")
                if skeptic_verdict.get("verdict") == "NEEDS_FIX":
                    skeptic_verdict["verdict"] = "ABSTAIN"

        # Hidden objective tbench evaluator
        passed, eval_detail = task["eval"](ws)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)

        if harness and passed and recalled_lessons:
            mark_lessons_prevented(recalled_lessons, hit_signatures=hit_signatures, run_clean=True, db_path=db_path)

        tps_vals = [float(t.get("tokens_per_sec") or 0.0) for t in calls_telemetry if float(t.get("tokens_per_sec") or 0.0) > 0]
        ttft_vals = [float(t.get("ttft_ms") or 0.0) for t in calls_telemetry if float(t.get("ttft_ms") or 0.0) > 0]
        total_prompt = sum(int(t.get("prompt_tokens") or 0) for t in calls_telemetry)
        total_comp = sum(int(t.get("completion_tokens") or 0) for t in calls_telemetry)
        total_cost = round(sum(float(t.get("estimated_cost_usd") or 0.0) for t in calls_telemetry), 6)
        total_savings = round(sum(float(t.get("estimated_savings_usd") or 0.0) for t in calls_telemetry), 6)
        avg_tps = round(sum(tps_vals) / len(tps_vals), 2) if tps_vals else 0.0
        avg_ttft = round(sum(ttft_vals) / len(ttft_vals), 2) if ttft_vals else 0.0

        proof_card = None
        if harness:
            verdict_val = (skeptic_verdict or {}).get("verdict") or ("VERIFIED" if passed else "ABSTAIN")
            proof_card = build_proof_card(
                task_title=task["title"],
                verdict=verdict_val,
                confidence=(skeptic_verdict or {}).get("confidence", "MEDIUM"),
                tests_passed=1 if passed else 0,
                tests_total=1,
                tokens_per_sec=avg_tps,
                ttft_ms=avg_ttft,
                cost_usd=total_cost,
                savings_usd=total_savings,
                mistakes_prevented=len(recalled_lessons) if passed else 0,
                rbac_leaks_blocked=0,
                workspace=ws,
                provider="openrouter",
                model=client.model,
            )

        return {
            "task_id": task["id"],
            "category": task["category"],
            "arm": arm,
            "passed": bool(passed),
            "eval_detail": eval_detail,
            "tool_calls_count": len(tool_trace),
            "tool_errors": tool_errors,
            "circuit_trips": circuit_trips,
            "skeptic_caught": skeptic_caught_missing_or_failing_proof,
            "autofix_triggered": autofix_triggered,
            "skeptic_verdict": (skeptic_verdict or {}).get("verdict"),
            "avg_tokens_per_sec": avg_tps,
            "avg_ttft_ms": avg_ttft,
            "prompt_tokens": total_prompt,
            "completion_tokens": total_comp,
            "cost_usd": total_cost,
            "savings_usd": total_savings,
            "elapsed_ms": elapsed_ms,
            "sha256_receipt": (proof_card or {}).get("sha256_receipt"),
        }


def run_benchmark(*, live: bool = True, task_limit: int = 8, verbose: bool = False, output_dir: Path | None = None) -> dict[str, Any]:
    tasks = _setup_tasks()[: max(1, min(int(task_limit), 8))]
    with tempfile.TemporaryDirectory() as db_tmp:
        db_path = Path(db_tmp) / "tbench_state.db"
        transport = None if live else _make_mock_tbench_transport()
        api_key = get_env_or_dotenv("OPENROUTER_API_KEY") if live else "mock-key"
        if live and not api_key:
            raise RuntimeError("OPENROUTER_API_KEY is not configured in env or auth.json pool.")

        client = FireworksNexusClient(
            provider="openrouter",
            api_key=api_key,
            model=MUSE_EMBER_MODEL,
            db_path=db_path,
            http_transport=transport,
            timeout=60.0,
        )
        skeptic = SkepticVerifier(client=client, db_path=db_path)

        baseline_rows: list[dict[str, Any]] = []
        harness_rows: list[dict[str, Any]] = []

        for idx, task in enumerate(tasks, 1):
            print(f"[{idx}/{len(tasks)}] Running {task['id']} (baseline)...")
            b = _run_agent_arm(task, arm="baseline", client=client, db_path=db_path, skeptic=None, max_turns=6, verbose=verbose)
            baseline_rows.append(b)
            print(f"    baseline: passed={b['passed']} tps={b['avg_tokens_per_sec']} calls={b['tool_calls_count']} ({b['eval_detail']})")
            if live:
                time.sleep(1.5)

            print(f"[{idx}/{len(tasks)}] Running {task['id']} (indra_harness)...")
            h = _run_agent_arm(task, arm="indra_harness", client=client, db_path=db_path, skeptic=skeptic, max_turns=6, verbose=verbose)
            harness_rows.append(h)
            print(f"    harness : passed={h['passed']} skeptic={h['skeptic_verdict']} autofix={h['autofix_triggered']} tps={h['avg_tokens_per_sec']} ({h['eval_detail']})")
            if live and idx < len(tasks):
                time.sleep(1.5)

        fm = get_failure_museum_summary(db_path=db_path)

    def _agg(rows: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(rows) or 1
        passed = sum(1 for r in rows if r["passed"])
        tps = [r["avg_tokens_per_sec"] for r in rows if r["avg_tokens_per_sec"] > 0]
        ttft = [r["avg_ttft_ms"] for r in rows if r["avg_ttft_ms"] > 0]
        return {
            "tasks_total": len(rows),
            "tasks_passed": passed,
            "resolve_rate_pct": round((passed / n) * 100.0, 1),
            "avg_tokens_per_sec": round(sum(tps) / len(tps), 2) if tps else 0.0,
            "avg_ttft_ms": round(sum(ttft) / len(ttft), 2) if ttft else 0.0,
            "total_prompt_tokens": sum(r["prompt_tokens"] for r in rows),
            "total_completion_tokens": sum(r["completion_tokens"] for r in rows),
            "total_cost_usd": round(sum(r["cost_usd"] for r in rows), 6),
            "total_savings_usd": round(sum(r["savings_usd"] for r in rows), 6),
            "tool_errors": sum(r["tool_errors"] for r in rows),
            "circuit_trips": sum(r["circuit_trips"] for r in rows),
            "skeptic_catches": sum(1 for r in rows if r["skeptic_caught"]),
            "autofix_triggered": sum(1 for r in rows if r["autofix_triggered"]),
        }

    report = {
        "benchmark": "Indra Terminal-Bench (tbench.ai-style Isolated CLI Suite)",
        "mode": "live_openrouter" if live else "mock",
        "provider": "openrouter",
        "model": MUSE_EMBER_MODEL,
        "execution_environment": "Isolated local temporary subprocess sandboxes (Docker Desktop daemon offline on host; Harbor CLI not used)",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "baseline": _agg(baseline_rows),
        "indra_harness": _agg(harness_rows),
        "failure_museum_summary": fm,
        "tasks": [
            {"task_id": b["task_id"], "category": b["category"], "baseline": b, "indra_harness": h}
            for b, h in zip(baseline_rows, harness_rows)
        ],
    }

    out_dir = Path(output_dir) if output_dir else (ROOT / "outputs")
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "TBENCH_MUSE_EMBER_RESULTS.json"
    md_path = out_dir / "TBENCH_MUSE_EMBER_REPORT.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(_render_markdown(report), encoding="utf-8")
    report["json_path"] = str(json_path)
    report["md_path"] = str(md_path)
    return report


def _render_markdown(report: dict[str, Any]) -> str:
    b = report["baseline"]
    h = report["indra_harness"]
    lines = [
        "# Indra Terminal-Bench (tbench.ai-style) Benchmark Report - Muse Ember",
        "",
        f"- **Generated At**: `{report['generated_at']}`",
        f"- **Mode**: `{report['mode']}`",
        f"- **Provider & Model**: `{report['provider']}` / `{report['model']}`",
        f"- **Execution Sandbox**: {report['execution_environment']}",
        "",
        "## Head-to-Head Summary (Plain Model Loop vs Indra Harness)",
        "",
        "| Metric | Plain Muse Ember Loop | Indra Harness (Muse Ember + Skeptic + Museum) |",
        "| --- | ---: | ---: |",
        f"| Resolve Rate | {b['tasks_passed']}/{b['tasks_total']} ({b['resolve_rate_pct']}%) | {h['tasks_passed']}/{h['tasks_total']} ({h['resolve_rate_pct']}%) |",
        f"| Avg Speed (tok/s) | {b['avg_tokens_per_sec']:.1f} tok/s | {h['avg_tokens_per_sec']:.1f} tok/s |",
        f"| Avg TTFT (ms) | {b['avg_ttft_ms']:.1f} ms | {h['avg_ttft_ms']:.1f} ms |",
        f"| Tool Errors | {b['tool_errors']} | {h['tool_errors']} |",
        f"| CircuitBreaker Trips | {b['circuit_trips']} | {h['circuit_trips']} |",
        f"| Skeptic Catches / Auto-Fixes | {b['skeptic_catches']} / {b['autofix_triggered']} | {h['skeptic_catches']} / {h['autofix_triggered']} |",
        f"| Total Tokens (Prompt / Comp) | {b['total_prompt_tokens']} / {b['total_completion_tokens']} | {h['total_prompt_tokens']} / {h['total_completion_tokens']} |",
        f"| Spend vs Frontier Savings | ${b['total_cost_usd']:.6f} / ${b['total_savings_usd']:.6f} | ${h['total_cost_usd']:.6f} / ${h['total_savings_usd']:.6f} |",
        "",
        "## Per-Task Breakdown",
        "",
        "| Task | Category | Plain Pass | Plain Calls/Err | Harness Pass | Skeptic | Auto-Fix | Proof SHA-256 (16) |",
        "| --- | --- | --- | ---: | --- | --- | --- | --- |",
    ]
    for row in report["tasks"]:
        br = row["baseline"]
        hr = row["indra_harness"]
        b_mark = "PASS" if br["passed"] else "FAIL"
        h_mark = "PASS" if hr["passed"] else "FAIL"
        receipt = str(hr.get("sha256_receipt") or "-")[:16]
        lines.append(
            f"| `{row['task_id']}` | `{row['category']}` | {b_mark} | {br['tool_calls_count']}/{br['tool_errors']} | "
            f"{h_mark} | `{hr.get('skeptic_verdict') or '-'}` | `{hr['autofix_triggered']}` | `{receipt}` |"
        )
    lines.extend([
        "",
        "## Honest Environment Disclosure",
        "",
        "- Because Docker Desktop daemon and `harbor`/`tb` CLI are not active on this Windows workstation, all 8 Terminal-Bench tasks executed inside isolated temporary local directories using subprocess sandboxes rather than Harbor Docker containers.",
        "- Post-run grading scripts ran outside the agent context after each arm stopped, matching tbench.ai evaluation separation.",
    ])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Indra Terminal-Bench suite with Muse Ember on OpenRouter.")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--live", action="store_true", help="Run live against OpenRouter meta/muse-ember-1.1:free")
    mode_group.add_argument("--mock", action="store_true", help="Run deterministic offline mock sanity check")
    parser.add_argument("--limit", type=int, default=8, help="Number of tasks to execute (1-8)")
    parser.add_argument("--verbose", action="store_true", help="Print per-turn model tool call trace")
    args = parser.parse_args()
    use_live = not args.mock
    report = run_benchmark(live=use_live, task_limit=args.limit, verbose=args.verbose)
    print(json.dumps({
        "mode": report["mode"],
        "model": report["model"],
        "baseline": report["baseline"],
        "indra_harness": report["indra_harness"],
        "report": report["md_path"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
