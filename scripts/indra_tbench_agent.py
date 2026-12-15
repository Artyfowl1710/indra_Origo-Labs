"""Official Harbor / Terminal-Bench Docker Adapter & Head-to-Head Harness Runner.

Runs official Harbor Terminal-Bench tasks (`terminal-bench@2.0`) inside isolated Docker
containers and grades with official hidden Terminal-Bench verifiers (`tests/test.sh`).

Supports two apples-to-apples arms on the exact same provider and model:
  - baseline: Plain tool-calling loop with zero Indra guardrails.
  - indra:    Phase 1 payload validation + CircuitBreaker, Phase 4A session sanitization
              & reasoning gate, and Phase 5 Failure Museum (<=300 tokens) + Independent
              Skeptic Verifier (strict JSON mode when supported, max 1 auto-fix loop).

Can be invoked either:
  1. Directly by Harbor CLI:
     harbor run -d terminal-bench@2.0 -t fix-git \
       --agent-import-path scripts.indra_tbench_agent:IndraHarborAgent -m auto/coding:free
  2. Via this module's staged runner / CLI:
     python scripts/indra_tbench_agent.py --arm both --tasks fix-git,cobol-modernization
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import logging
import os
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
import time
import tomllib
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = ROOT.parent
HERMES_ROOT = ROOT / "indra" / "SIH-26" / "hermes-agent"
for _p in (str(ROOT), str(HERMES_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from agent.failure_museum import (  # noqa: E402
    format_guardrail_block,
    get_failure_museum_summary,
    mark_lessons_prevented,
    recall_lessons,
    record_failure_event,
)
from agent.fireworks_nexus import (  # noqa: E402
    FireworksNexusClient,
    get_env_or_dotenv,
    model_supports_reasoning,
    resolve_nexus_target,
)
from agent.skeptic_verifier import SkepticVerifier, _deterministic_audit, sanitize_evidence_for_skeptic  # noqa: E402
from agent.tool_reliability import CircuitBreaker, validate_payload  # noqa: E402

from harbor.agents.base import AgentCapabilities, BaseAgent  # noqa: E402
from harbor.environments.base import BaseEnvironment  # noqa: E402
from harbor.job import Job  # noqa: E402
from harbor.models.agent.context import AgentContext  # noqa: E402
from harbor.models.environment_type import EnvironmentType  # noqa: E402
from harbor.models.job.config import DatasetConfig, JobConfig, TaskConfig  # noqa: E402
from harbor.models.trial.config import AgentConfig, EnvironmentConfig  # noqa: E402


OFFICIAL_DATASET_NAME = "terminal-bench"
OFFICIAL_DATASET_VERSION = "2.0"

STAGE1_SMOKE_TASKS = ["fix-git", "cobol-modernization"]
STAGE2_ABLATION_TASKS = [
    # Easy (3)
    "fix-git",
    "cobol-modernization",
    "overfull-hbox",
    # Medium (4)
    "log-summary-date-ranges",
    "sqlite-db-truncate",
    "sanitize-git-repo",
    "openssl-selfsigned-cert",
    # Hard (3)
    "cancel-async-tasks",
    "fix-code-vulnerability",
    "configure-git-webserver",
]

DEFAULT_FREEAI_BASE_URL = "https://www.freeai.com/api/v1"
DEFAULT_FREEAI_MODEL = "auto/coding:free"

CONTAINER_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "bash_exec",
            "description": "Execute a shell command inside the Linux task container and return exit_code, stdout, stderr.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to run inside bash."},
                    "timeout_sec": {"type": "integer", "description": "Timeout in seconds (5-180, default 60)."},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a line-numbered slice of a text file inside the task container.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path inside container (relative to cwd or absolute)."},
                    "start_line": {"type": "integer", "description": "1-based start line (default 1)."},
                    "end_line": {"type": "integer", "description": "1-based inclusive end line (default 250)."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a UTF-8 file inside the task container cleanly (keep content <= 20000 chars per write).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Destination file path inside container."},
                    "content": {"type": "string", "description": "Complete UTF-8 file contents."},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "List entries inside a directory in the task container.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory path inside container (default '.')."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "Call only after you have verified your solution on disk inside the container.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string", "description": "Concise factual summary of verified changes."},
                },
                "required": ["summary"],
            },
        },
    },
]
TOOL_SCHEMA_MAP: dict[str, dict[str, Any]] = {t["function"]["name"]: t for t in CONTAINER_TOOLS}

_TEST_CMD_RE = re.compile(
    r"(?:pytest|unittest|cargo\s+test|go\s+test|npm\s+test|ctest|make\s+check|make\s+test|"
    r"python3?\s+-m\s+pytest|python3?\s+.*test|git\s+status|openssl\s+verify|pdflatex|sqlite3)",
    re.IGNORECASE,
)


def _clip_text(text: str | None, limit: int = 4500) -> str:
    s = str(text or "")
    if len(s) <= limit:
        return s
    head = limit // 2
    tail = limit - head - 32
    return f"{s[:head]}\n...[truncated {len(s) - limit} chars]...\n{s[-tail:]}"


def resolve_endpoint_config(
    *,
    provider: str = "freeai",
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    api_key_env: str | None = None,
) -> dict[str, str]:
    """Resolve OpenAI-compatible inference settings from env vars or Indra provider registry without hardcoding secrets."""
    prov = (provider or os.getenv("INDRA_TBENCH_PROVIDER") or "freeai").strip().lower()
    if prov in {"freeai", "custom", "openai"}:
        resolved_base = (
            base_url
            or os.getenv("FREEAI_BASE_URL")
            or os.getenv("OPENAI_BASE_URL")
            or (DEFAULT_FREEAI_BASE_URL if prov == "freeai" else "")
        ).strip().rstrip("/")
        key_candidates = [k for k in (api_key_env, "FREEAI_API_KEY", "OPENAI_API_KEY") if k]
        resolved_key = (api_key or "").strip()
        if not resolved_key:
            for kname in key_candidates:
                val = os.getenv(kname, "").strip()
                if val:
                    resolved_key = val
                    break
        resolved_model = (
            model
            or os.getenv("FREEAI_MODEL")
            or os.getenv("INDRA_TBENCH_MODEL")
            or (DEFAULT_FREEAI_MODEL if prov == "freeai" else "")
        ).strip()
        return {
            "provider": prov,
            "base_url": resolved_base,
            "api_key": resolved_key,
            "model": resolved_model,
        }
    target = resolve_nexus_target(
        provider=prov,
        model_override=model,
        base_url_override=base_url,
        api_key_override=api_key,
    )
    if api_key_env and os.getenv(api_key_env, "").strip():
        target["api_key"] = os.getenv(api_key_env, "").strip()
    return target


def _safe_json_parse(raw_args: Any) -> tuple[Any, str | None]:
    if isinstance(raw_args, dict):
        return raw_args, None
    txt = str(raw_args or "").strip()
    if not txt:
        return None, "empty tool arguments"
    try:
        return json.loads(txt), None
    except ValueError as exc:
        return None, f"invalid JSON tool arguments: {exc}"


def _extract_actual_cost_usd(raw_packet: dict[str, Any], provider: str, model: str, fallback_cost: float) -> float:
    usage = raw_packet.get("usage") if isinstance(raw_packet.get("usage"), dict) else {}
    if "cost" in usage and usage["cost"] is not None:
        try:
            return round(max(0.0, float(usage["cost"])), 6)
        except (TypeError, ValueError):
            pass
    if provider == "freeai" or ":free" in (model or "").lower():
        return 0.0
    return round(max(0.0, float(fallback_cost or 0.0)), 6)


def _is_transient_llm_error(exc: Exception) -> bool:
    if isinstance(exc, (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError)):
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ("http 429", "http 502", "http 503", "http 504", "timed out", "connection"))


def _call_with_transient_retries(fn: Any, *args: Any, max_attempts: int = 2, **kwargs: Any) -> Any:
    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            last_exc = exc
            if attempt + 1 >= max_attempts or not _is_transient_llm_error(exc):
                raise
            time.sleep(2.0 * (attempt + 1))
    if last_exc is not None:
        raise last_exc


def _baseline_raw_chat(
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    temperature: float = 0.0,
    max_tokens: int = 8192,
    timeout: float = 95.0,
) -> dict[str, Any]:
    """Plain baseline OpenAI-compatible streaming call with ZERO Phase 4A/Phase 1/Phase 5 harness layers."""
    headers = {
        "Accept": "text/event-stream",
        "Content-Type": "application/json",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
    }
    url = f"{base_url.rstrip('/')}/chat/completions"
    content_parts: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    usage_packet: dict[str, Any] = {}
    first_token_at: float | None = None
    started = time.perf_counter()

    stream_timeout = httpx.Timeout(connect=10.0, read=60.0, write=15.0, pool=10.0)
    with httpx.Client(timeout=stream_timeout, follow_redirects=False) as client:
        for attempt in range(3):
            started = time.perf_counter()
            first_token_at = None
            content_parts = []
            calls = {}
            usage_packet = {}
            with client.stream("POST", url, json=payload, headers=headers) as resp:
                if resp.status_code in {429, 502, 503, 504} and attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                if resp.status_code >= 400:
                    snippet = resp.read().decode("utf-8", "replace")[:280]
                    raise RuntimeError(f"Baseline HTTP {resp.status_code}: {snippet}")
                ctype = resp.headers.get("content-type", "").lower()
                if "text/event-stream" not in ctype:
                    body = json.loads(resp.read().decode("utf-8", "replace"))
                    first_token_at = time.perf_counter()
                    usage_packet = body
                    raw_msg = dict(((body.get("choices") or [{}])[0]).get("message") or {"role": "assistant", "content": ""})
                    break
                for line in resp.iter_lines():
                    if (time.perf_counter() - started) > timeout:
                        raise httpx.ReadTimeout(f"Baseline stream exceeded wall-clock timeout ({timeout:.0f}s).")
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        pkt = json.loads(data)
                    except ValueError:
                        continue
                    if not isinstance(pkt, dict):
                        continue
                    if pkt.get("usage"):
                        usage_packet = pkt
                    choices = pkt.get("choices") or []
                    if choices and isinstance(choices[0], dict):
                        delta = choices[0].get("delta") or {}
                        tok = delta.get("content")
                        has_reasoning = bool(delta.get("reasoning") or delta.get("reasoning_content") or delta.get("reasoning_details"))
                        has_tool_delta = bool(delta.get("tool_calls"))
                        if (isinstance(tok, str) and tok) or has_reasoning or has_tool_delta:
                            if first_token_at is None:
                                first_token_at = time.perf_counter()
                        if isinstance(tok, str) and tok:
                            content_parts.append(tok)
                        for tc in delta.get("tool_calls") or []:
                            if not isinstance(tc, dict):
                                continue
                            idx = int(tc.get("index", 0))
                            entry = calls.setdefault(
                                idx,
                                {"id": tc.get("id") or f"call_{idx}", "type": "function", "function": {"name": "", "arguments": ""}},
                            )
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                entry["function"]["name"] += fn["name"]
                            if fn.get("arguments"):
                                entry["function"]["arguments"] += fn["arguments"]
                raw_msg = {"role": "assistant", "content": "".join(content_parts)}
                if calls:
                    raw_msg["tool_calls"] = [calls[k] for k in sorted(calls)]
                break

    finished = time.perf_counter()
    if first_token_at is None:
        first_token_at = finished
    ttft_ms = (first_token_at - started) * 1000.0
    gen_ms = max(10.0, (finished - first_token_at) * 1000.0) if ((finished - first_token_at) >= 0.02) else max(10.0, (finished - started) * 1000.0)
    usage = usage_packet.get("usage") if isinstance(usage_packet.get("usage"), dict) else {}
    prompt_toks = int(usage.get("prompt_tokens") or 0)
    comp_toks = int(usage.get("completion_tokens") or 0)
    details = usage.get("prompt_tokens_details") if isinstance(usage.get("prompt_tokens_details"), dict) else {}
    cached_toks = int(usage.get("cached_tokens") or details.get("cached_tokens") or 0)
    tps = (comp_toks / (gen_ms / 1000.0)) if comp_toks > 0 else 0.0
    cost_usd = _extract_actual_cost_usd(usage_packet, "freeai" if "freeai" in base_url else "custom", str(usage_packet.get("model") or model), 0.0)
    return {
        "message": raw_msg,
        "telemetry": {
            "ttft_ms": round(ttft_ms, 2),
            "generation_time_ms": round(gen_ms, 2),
            "tokens_per_sec": round(tps, 2),
            "prompt_tokens": prompt_toks,
            "cached_tokens": cached_toks,
            "completion_tokens": comp_toks,
            "estimated_cost_usd": cost_usd,
            "model": str(usage_packet.get("model") or model),
        },
        "raw": usage_packet,
    }


async def _exec_container_tool(
    environment: BaseEnvironment,
    tool_name: str,
    args: dict[str, Any],
    *,
    modified_paths: set[str],
) -> tuple[dict[str, Any], str, dict[str, Any] | None]:
    """Execute a container-side tool via Harbor BaseEnvironment.exec and return (result, category, test_run)."""
    if tool_name == "bash_exec":
        cmd = str(args.get("command") or "")
        to_sec = max(5, min(180, int(args.get("timeout_sec") or 60)))
        res = await environment.exec(command=cmd, timeout_sec=to_sec)
        payload = {
            "exit_code": int(res.return_code),
            "stdout": _clip_text(res.stdout),
            "stderr": _clip_text(res.stderr),
        }
        cat = "ok" if res.return_code == 0 else "tool_error"
        test_rec = None
        if _TEST_CMD_RE.search(cmd):
            test_rec = {
                "name": cmd[:90],
                "exit_code": int(res.return_code),
                "passed": 1 if res.return_code == 0 else 0,
                "failed": 0 if res.return_code == 0 else 1,
                "detail": _clip_text((res.stdout or "") + "\n" + (res.stderr or ""), 350),
            }
        return payload, cat, test_rec

    if tool_name == "read_file":
        path = str(args.get("path") or "")
        s_line = max(1, int(args.get("start_line") or 1))
        e_line = max(s_line, min(s_line + 400, int(args.get("end_line") or (s_line + 249))))
        qpath = shlex.quote(path)
        cmd = f"nl -ba -- {qpath} | sed -n '{s_line},{e_line}p'"
        res = await environment.exec(command=cmd, timeout_sec=30)
        if res.return_code != 0:
            return {"exit_code": int(res.return_code), "error": _clip_text(res.stderr or res.stdout or "read failed", 1200)}, "tool_error", None
        return {"path": path, "start_line": s_line, "end_line": e_line, "content": _clip_text(res.stdout, 6000)}, "ok", None

    if tool_name == "write_file":
        path = str(args.get("path") or "")
        content = str(args.get("content") if args.get("content") is not None else "")
        raw_bytes = content.encode("utf-8")
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        parent = posixpath.dirname(path) or "."
        qpath = shlex.quote(path)
        qparent = shlex.quote(parent)
        cmd = (
            f"mkdir -p -- {qparent} && "
            f"printf '%s' {shlex.quote(b64)} | base64 -d > {qpath} && "
            f"wc -c < {qpath} && sha256sum -- {qpath}"
        )
        res = await environment.exec(command=cmd, timeout_sec=30)
        if res.return_code != 0:
            return {"exit_code": int(res.return_code), "error": _clip_text(res.stderr or res.stdout or "write failed", 1200)}, "tool_error", None
        modified_paths.add(path)
        lines = (res.stdout or "").strip().splitlines()
        disk_bytes = lines[0].strip() if lines else str(len(raw_bytes))
        disk_hash = (lines[1].split()[0] if len(lines) > 1 and lines[1].split() else hashlib.sha256(raw_bytes).hexdigest())
        return {"path": path, "bytes_written": int(disk_bytes) if disk_bytes.isdigit() else len(raw_bytes), "sha256": disk_hash, "exit_code": 0}, "ok", None

    if tool_name == "list_dir":
        path = str(args.get("path") or ".")
        cmd = f"ls -la -- {shlex.quote(path)} | head -n 200"
        res = await environment.exec(command=cmd, timeout_sec=20)
        if res.return_code != 0:
            return {"exit_code": int(res.return_code), "error": _clip_text(res.stderr or res.stdout or "ls failed", 1000)}, "tool_error", None
        return {"path": path, "entries": _clip_text(res.stdout, 5000)}, "ok", None

    if tool_name == "finish":
        return {"status": "finish_requested", "summary": str(args.get("summary") or "")[:400]}, "ok", None

    return {"error": f"Unknown tool '{tool_name}'."}, "invalid_tool_call", None


async def _collect_container_disk_hashes(environment: BaseEnvironment, paths: set[str]) -> list[dict[str, Any]]:
    """Verify actual disk existence, byte size, and SHA-256 checksum inside container for Skeptic ground truth."""
    hashes: list[dict[str, Any]] = []
    target_paths = sorted(p for p in paths if p)[:15]
    if not target_paths:
        res = await environment.exec(
            command="find . -maxdepth 2 -type f ! -path '*/.git/*' | head -n 12 | xargs -r sha256sum",
            timeout_sec=20,
        )
        if res.return_code == 0 and res.stdout:
            for line in res.stdout.strip().splitlines()[:12]:
                parts = line.split(None, 1)
                if len(parts) == 2:
                    hashes.append({"path": parts[1], "exists": True, "bytes": 1, "sha256": parts[0]})
        return hashes

    for p in target_paths:
        qp = shlex.quote(p)
        res = await environment.exec(command=f"test -f {qp} && wc -c < {qp} && sha256sum -- {qp}", timeout_sec=15)
        if res.return_code == 0 and res.stdout:
            lines = res.stdout.strip().splitlines()
            b = int(lines[0].strip()) if lines and lines[0].strip().isdigit() else 0
            h = lines[1].split()[0] if len(lines) > 1 and lines[1].split() else ""
            hashes.append({"path": p, "exists": True, "bytes": b, "sha256": h})
        else:
            hashes.append({"path": p, "exists": False, "bytes": 0, "sha256": ""})
    return hashes


class IndraHarborAgent(BaseAgent):
    """Official Harbor BaseAgent supporting `--arm baseline` and `--arm indra` ablation."""

    DEFAULT_ARM = "indra"
    capabilities = AgentCapabilities()

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        logger: logging.Logger | None = None,
        **kwargs: Any,
    ) -> None:
        self.arm = str(kwargs.pop("arm", os.getenv("INDRA_TBENCH_ARM", self.DEFAULT_ARM))).strip().lower()
        if self.arm not in {"baseline", "indra"}:
            raise ValueError(f"Unsupported arm '{self.arm}'; expected 'baseline' or 'indra'.")
        self.provider = str(kwargs.pop("provider", os.getenv("INDRA_TBENCH_PROVIDER", "freeai"))).strip().lower()
        self.endpoint_url = str(kwargs.pop("endpoint_url", os.getenv("INDRA_TBENCH_BASE_URL", ""))).strip() or None
        self.api_key_env = str(kwargs.pop("api_key_env", os.getenv("INDRA_TBENCH_API_KEY_ENV", ""))).strip() or None
        self.max_turns = max(4, min(32, int(kwargs.pop("max_turns", os.getenv("INDRA_TBENCH_MAX_TURNS", "22")))))
        self.state_db_path = str(kwargs.pop("db_path", os.getenv("INDRA_TBENCH_STATE_DB", ""))).strip() or None
        self.run_id = str(kwargs.pop("run_id", os.getenv("INDRA_TBENCH_RUN_ID", uuid.uuid4().hex[:12]))).strip()
        self.supports_reasoning = bool(kwargs.pop("supports_reasoning", False))
        self.skeptic_model = str(kwargs.pop("skeptic_model", os.getenv("INDRA_TBENCH_SKEPTIC_MODEL", ""))).strip() or None
        super().__init__(logs_dir=logs_dir, model_name=model_name, logger=logger, **kwargs)
        self._resolved_conn = resolve_endpoint_config(
            provider=self.provider,
            model=self.model_name,
            base_url=self.endpoint_url,
            api_key_env=self.api_key_env,
        )
        if not self._resolved_conn.get("api_key") or not self._resolved_conn.get("base_url") or not self._resolved_conn.get("model"):
            raise RuntimeError(
                f"Endpoint credentials incomplete for provider '{self.provider}' "
                f"(base_url={bool(self._resolved_conn.get('base_url'))}, "
                f"model={bool(self._resolved_conn.get('model'))}, "
                f"has_key={bool(self._resolved_conn.get('api_key'))})."
            )

    @staticmethod
    def name() -> str:
        return "indra-harness"

    def version(self) -> str | None:
        return "5.6b"

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        logs_path = Path(self.logs_dir)
        logs_path.mkdir(parents=True, exist_ok=True)
        db_path = Path(self.state_db_path) if self.state_db_path else (logs_path / f"tbench_{self.arm}_state.db")

        base_url = self._resolved_conn["base_url"]
        api_key = self._resolved_conn["api_key"]
        model = self._resolved_conn["model"]

        metrics: dict[str, Any] = {
            "arm": self.arm,
            "provider": self.provider,
            "model": model,
            "resolved_upstream_models": [],
            "turns": 0,
            "tool_calls": 0,
            "tool_errors": 0,
            "payload_dropped": 0,
            "circuit_trips": 0,
            "skeptic_catches": 0,
            "auto_fix_triggered": 0,
            "auto_fix_resolved": 0,
            "skeptic_verdict": "SKIPPED" if self.arm == "baseline" else "PENDING",
            "museum_recalled": 0,
            "museum_prevented": 0,
            "prompt_tokens": 0,
            "cached_tokens": 0,
            "completion_tokens": 0,
            "cost_usd": 0.0,
            "ttft_ms_samples": [],
            "tps_samples": [],
            "duration_sec": 0.0,
        }

        t0 = time.perf_counter()
        modified_paths: set[str] = set()
        tool_outputs: list[dict[str, Any]] = []
        test_runs_indexed: list[tuple[int, dict[str, Any]]] = []
        last_mutation_idx = 0
        auto_fix_start_idx = 0
        hit_signatures: set[str] = set()
        builder_completed = False

        pwd_res = await environment.exec(command="pwd && ls -la | head -n 40", timeout_sec=15)
        cwd_snapshot = _clip_text(pwd_res.stdout or "", 1200)

        recalled_lessons: list[dict[str, Any]] = []
        guardrail_block = ""
        builder_client: FireworksNexusClient | None = None
        breaker: CircuitBreaker | None = None

        if self.arm == "indra":
            builder_client = FireworksNexusClient(
                provider=self.provider,
                base_url=base_url,
                api_key=api_key,
                model=model,
                db_path=db_path,
                timeout=95.0,
                supports_reasoning=self.supports_reasoning,
                is_mock=False,
            )
            breaker = CircuitBreaker(threshold=2)
            recalled_lessons = recall_lessons(instruction, limit=3, db_path=db_path)
            metrics["museum_recalled"] = len(recalled_lessons)
            guardrail_block = format_guardrail_block(recalled_lessons, max_tokens=300)
            sys_prompt = (
                "You are Indra Engineering Harness operating inside an isolated Linux container.\n"
                "Rules:\n"
                "1. Inspect the workspace and read relevant files carefully before editing.\n"
                "2. Keep write_file payloads complete and well-formed (or split oversized files cleanly).\n"
                "3. Always run real verification commands via bash_exec (tests, exit codes, disk checks) before calling finish.\n"
                "4. Never claim completion without verified command output on disk.\n"
                "5. Implement target files early (within ~6 turns) and verify against actual inputs before your turn budget runs out.\n"
                + (f"\n{guardrail_block}\n" if guardrail_block else "")
            )
        else:
            sys_prompt = (
                "You are a terminal software engineering agent inside a Linux container. "
                "Use the provided tools to solve the user's task, then stop when complete."
            )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            {
                "role": "user",
                "content": f"Task Instruction:\n{instruction.strip()}\n\nCurrent Container Context:\n{cwd_snapshot}",
            },
        ]

        async def run_builder_turns(turn_budget: int, fix_issues: list[str] | None = None) -> str:
            nonlocal builder_completed
            if fix_issues:
                bullet = "\n".join(f"- {iss}" for iss in fix_issues[:5])
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Independent Skeptic Verifier flagged unresolved issues against ground-truth evidence:\n"
                            f"{bullet}\nFix every issue inside the container and run a final verification check before calling finish."
                        ),
                    }
                )
            final_text = ""
            for _ in range(turn_budget):
                metrics["turns"] += 1
                if self.arm == "indra":
                    assert builder_client is not None
                    res = await asyncio.to_thread(
                        _call_with_transient_retries,
                        builder_client.chat_completion,
                        messages,
                        tools=CONTAINER_TOOLS,
                        temperature=0.0,
                        max_tokens=8192,
                        run_id=self.run_id,
                        session_id=self.session_id or "",
                        stream=True,
                        persist_telemetry=True,
                    )
                else:
                    res = await asyncio.to_thread(
                        _call_with_transient_retries,
                        _baseline_raw_chat,
                        base_url=base_url,
                        api_key=api_key,
                        model=model,
                        messages=messages,
                        tools=CONTAINER_TOOLS,
                        temperature=0.0,
                        max_tokens=8192,
                    )

                tel = res.get("telemetry") or {}
                raw_pkt = res.get("raw") or {}
                up_model = str(tel.get("model") or model)
                if up_model and up_model not in metrics["resolved_upstream_models"]:
                    metrics["resolved_upstream_models"].append(up_model)
                metrics["prompt_tokens"] += int(tel.get("prompt_tokens") or 0)
                metrics["cached_tokens"] += int(tel.get("cached_tokens") or 0)
                metrics["completion_tokens"] += int(tel.get("completion_tokens") or 0)
                metrics["cost_usd"] += _extract_actual_cost_usd(
                    raw_pkt,
                    self.provider,
                    up_model,
                    float(tel.get("estimated_cost_usd") or 0.0),
                )
                if float(tel.get("ttft_ms") or 0.0) > 0:
                    metrics["ttft_ms_samples"].append(float(tel["ttft_ms"]))
                if float(tel.get("tokens_per_sec") or 0.0) > 0:
                    metrics["tps_samples"].append(float(tel["tokens_per_sec"]))

                msg = dict(res.get("message") or {"role": "assistant", "content": ""})
                tool_calls = msg.get("tool_calls") or []
                final_text = str(msg.get("content") or "")

                if self.arm == "indra":
                    # JSON-safe normalized assistant history (without raw reasoning blobs).
                    clean_assistant: dict[str, Any] = {"role": "assistant", "content": final_text}
                    if tool_calls:
                        norm_calls = []
                        for idx, tc in enumerate(tool_calls):
                            fn = tc.get("function") or {}
                            parsed_a, _ = _safe_json_parse(fn.get("arguments"))
                            arg_str = json.dumps(parsed_a, ensure_ascii=True) if isinstance(parsed_a, dict) else str(fn.get("arguments") or "{}")
                            norm_calls.append(
                                {
                                    "id": str(tc.get("id") or f"call_{idx}"),
                                    "type": "function",
                                    "function": {"name": str(fn.get("name") or ""), "arguments": arg_str},
                                }
                            )
                        clean_assistant["tool_calls"] = norm_calls
                    messages.append(clean_assistant)
                else:
                    messages.append(msg)

                if not tool_calls:
                    if final_text.strip():
                        builder_completed = True
                    break

                finish_called = False
                for idx, tc in enumerate(tool_calls):
                    metrics["tool_calls"] += 1
                    cid = str(tc.get("id") or f"call_{idx}")
                    fn = tc.get("function") or {}
                    tname = str(fn.get("name") or "")
                    parsed_args, parse_err = _safe_json_parse(fn.get("arguments"))

                    if self.arm == "indra":
                        assert breaker is not None
                        if parse_err is not None or not isinstance(parsed_args, dict):
                            metrics["tool_errors"] += 1
                            err_obj = {"error": f"Malformed tool JSON: {parse_err}", "code": "invalid_tool_call"}
                            breaker.record(tname, {"raw": str(fn.get("arguments") or "")[:64]}, "invalid_tool_call")
                            sig = f"tool_error:{tname}:invalid_json"
                            hit_signatures.add(sig)
                            record_failure_event(
                                signature=sig,
                                category="tool_error",
                                root_cause=err_obj["error"],
                                fix_rule=f"Emit valid JSON object arguments matching {tname} schema.",
                                keywords=[tname, "json", "arguments"],
                                db_path=db_path,
                            )
                            tool_outputs.append({"tool": tname, "category": "invalid_tool_call", "duration_ms": 0.0, "result": err_obj})
                            messages.append({"role": "tool", "tool_call_id": cid, "content": json.dumps(err_obj)})
                            continue

                        val_err = validate_payload(tname, parsed_args, TOOL_SCHEMA_MAP.get(tname))
                        if val_err is not None:
                            metrics["tool_errors"] += 1
                            metrics["payload_dropped"] += 1
                            cat = str(val_err.get("code") or "payload_dropped")
                            breaker.record(tname, parsed_args, cat)
                            sig = f"tool_error:{tname}:{cat}"
                            hit_signatures.add(sig)
                            record_failure_event(
                                signature=sig,
                                category="tool_error",
                                root_cause=str(val_err.get("error") or ""),
                                fix_rule=str(val_err.get("hint") or "Provide non-empty required parameters."),
                                keywords=[tname, cat],
                                db_path=db_path,
                            )
                            tool_outputs.append({"tool": tname, "category": cat, "duration_ms": 0.0, "result": val_err})
                            messages.append({"role": "tool", "tool_call_id": cid, "content": json.dumps(val_err)})
                            continue

                        tripped = breaker.check(tname, parsed_args)
                        if tripped is not None:
                            metrics["tool_errors"] += 1
                            metrics["circuit_trips"] += 1
                            sig = f"circuit_trip:{tname}"
                            hit_signatures.add(sig)
                            record_failure_event(
                                signature=sig,
                                category="circuit_trip",
                                root_cause=str(tripped.get("error") or ""),
                                fix_rule=str(tripped.get("hint") or "Change command or file strategy instead of repeating."),
                                keywords=[tname, "circuit_open"],
                                db_path=db_path,
                            )
                            tool_outputs.append({"tool": tname, "category": "circuit_open", "duration_ms": 0.0, "result": tripped})
                            messages.append({"role": "tool", "tool_call_id": cid, "content": json.dumps(tripped)})
                            continue

                    # Baseline fallback if args failed to parse cleanly
                    exec_args = parsed_args if isinstance(parsed_args, dict) else {}
                    t_tool_start = time.perf_counter()
                    tool_res, category, test_rec = await _exec_container_tool(
                        environment,
                        tname,
                        exec_args,
                        modified_paths=modified_paths,
                    )
                    dur_ms = round((time.perf_counter() - t_tool_start) * 1000.0, 2)
                    if category != "ok":
                        metrics["tool_errors"] += 1
                    if self.arm == "indra":
                        assert breaker is not None
                        breaker.record(tname, exec_args, category)
                        if category != "ok":
                            sig = f"tool_error:{tname}:{category}"
                            hit_signatures.add(sig)
                            record_failure_event(
                                signature=sig,
                                category="tool_error",
                                root_cause=str(tool_res.get("stderr") or tool_res.get("error") or "Command exited non-zero")[:300],
                                fix_rule="Inspect exit_code and stderr before retrying the exact same command.",
                                keywords=[tname, category],
                                db_path=db_path,
                            )
                    tool_outputs.append({"tool": tname, "category": category, "duration_ms": dur_ms, "result": tool_res})
                    if category == "ok" and (
                        tname == "write_file"
                        or (
                            tname == "bash_exec"
                            and any(
                                m in str(exec_args.get("command") or "")
                                for m in (">", "tee ", "sed -i", "git commit", "git checkout", "git reset", "git merge", "git rebase", "mv ", "cp ", "mkdir ", "sqlite3 ", "openssl ", "chmod ", "ln ", "touch ")
                            )
                        )
                    ):
                        last_mutation_idx = max(0, len(tool_outputs) - 1)
                    if test_rec is not None:
                        test_runs_indexed.append((len(tool_outputs) - 1, test_rec))
                    messages.append({"role": "tool", "tool_call_id": cid, "content": json.dumps(tool_res)})
                    if tname == "finish" and category == "ok":
                        finish_called = True
                        builder_completed = True
                if finish_called:
                    break
            return final_text

        try:
            builder_completed = False
            await run_builder_turns(self.max_turns)

            # Phase 5 Independent Skeptic Verifier + 1 bounded auto-fix loop (indra arm only).
            if self.arm == "indra":
                assert builder_client is not None
                skeptic_client = FireworksNexusClient(
                    provider=self.provider,
                    base_url=base_url,
                    api_key=api_key,
                    model=self.skeptic_model or model,
                    db_path=db_path,
                    timeout=60.0,
                    supports_reasoning=False,
                    is_mock=False,
                )
                skeptic = SkepticVerifier(client=skeptic_client, db_path=db_path)

                async def _gather_gt() -> dict[str, Any]:
                    nonlocal modified_paths
                    disk_hashes = await _collect_container_disk_hashes(environment, modified_paths)
                    eval_start = max(last_mutation_idx, auto_fix_start_idx)
                    post_tools = list(tool_outputs[eval_start:] if eval_start < len(tool_outputs) else tool_outputs[-8:])
                    if not post_tools:
                        post_tools = list(tool_outputs[-8:])
                    post_tests = [tr for idx, tr in test_runs_indexed if idx >= eval_start]
                    if not post_tests and test_runs_indexed and auto_fix_start_idx == 0:
                        post_tests = [test_runs_indexed[-1][1]]
                    if not builder_completed:
                        post_tools.append({
                            "tool": "builder_budget",
                            "category": "tool_error",
                            "duration_ms": 0.0,
                            "result": {"error": "Builder exhausted turn budget without finishing or verifying final state."},
                        })
                    return {
                        "tool_outputs": post_tools[-12:],
                        "test_runs": post_tests[-8:],
                        "disk_hashes": disk_hashes,
                        "policy_blocks": [],
                        "require_artifacts": bool(modified_paths),
                    }

                def _accumulate_skeptic_tel(vdict: dict[str, Any]) -> None:
                    stel = vdict.get("telemetry") or {}
                    raw_s = {}
                    if stel:
                        metrics["prompt_tokens"] += int(stel.get("prompt_tokens") or 0)
                        metrics["cached_tokens"] += int(stel.get("cached_tokens") or 0)
                        metrics["completion_tokens"] += int(stel.get("completion_tokens") or 0)
                        metrics["cost_usd"] += _extract_actual_cost_usd(
                            raw_s,
                            self.provider,
                            str(stel.get("model") or self.skeptic_model or model),
                            float(stel.get("estimated_cost_usd") or 0.0),
                        )
                        if float(stel.get("ttft_ms") or 0.0) > 0:
                            metrics["ttft_ms_samples"].append(float(stel["ttft_ms"]))
                        if float(stel.get("tokens_per_sec") or 0.0) > 0:
                            metrics["tps_samples"].append(float(stel["tokens_per_sec"]))

                gt1 = await _gather_gt()
                v1 = await asyncio.to_thread(
                    _call_with_transient_retries,
                    skeptic.verify,
                    goal=instruction,
                    ground_truth=gt1,
                    run_id=self.run_id,
                    session_id=self.session_id or "",
                    log_catch=True,
                )
                _accumulate_skeptic_tel(v1)
                if v1["verdict"] == "ABSTAIN":
                    det_issues, _, hard_fail = _deterministic_audit(sanitize_evidence_for_skeptic(gt1))
                    if hard_fail and det_issues:
                        v1["verdict"] = "NEEDS_FIX"
                        v1["issues"] = list(dict.fromkeys(det_issues + list(v1.get("issues") or [])))
                final_verdict = v1["verdict"]
                if v1["verdict"] in {"NEEDS_FIX", "ABSTAIN"}:
                    metrics["skeptic_catches"] += 1
                    hit_signatures.add(f"skeptic_catch:{v1['verdict'].lower()}")

                if v1["verdict"] == "NEEDS_FIX":
                    metrics["auto_fix_triggered"] += 1
                    auto_fix_start_idx = len(tool_outputs)
                    builder_completed = False
                    await run_builder_turns(8, fix_issues=list(v1.get("issues") or []))
                    gt2 = await _gather_gt()
                    v2 = await asyncio.to_thread(
                        _call_with_transient_retries,
                        skeptic.verify,
                        goal=instruction,
                        ground_truth=gt2,
                        run_id=self.run_id,
                        session_id=self.session_id or "",
                        log_catch=True,
                    )
                    _accumulate_skeptic_tel(v2)
                    if v2["verdict"] in {"NEEDS_FIX", "ABSTAIN"}:
                        metrics["skeptic_catches"] += 1
                    if v2["verdict"] == "VERIFIED":
                        metrics["auto_fix_resolved"] += 1
                    final_verdict = "ABSTAIN" if v2["verdict"] == "NEEDS_FIX" else v2["verdict"]

                metrics["skeptic_verdict"] = final_verdict
                prev = mark_lessons_prevented(
                    recalled_lessons,
                    hit_signatures=hit_signatures,
                    run_clean=(final_verdict == "VERIFIED" and metrics["tool_errors"] == 0),
                    db_path=db_path,
                )
                metrics["museum_prevented"] = int(prev.get("prevented_count") or 0)
        finally:
            metrics["duration_sec"] = round(time.perf_counter() - t0, 2)
            metrics["avg_ttft_ms"] = (
                round(sum(metrics["ttft_ms_samples"]) / len(metrics["ttft_ms_samples"]), 2)
                if metrics["ttft_ms_samples"]
                else 0.0
            )
            metrics["avg_tokens_per_sec"] = (
                round(sum(metrics["tps_samples"]) / len(metrics["tps_samples"]), 2)
                if metrics["tps_samples"]
                else 0.0
            )
            metrics["cost_usd"] = round(float(metrics["cost_usd"]), 6)

            # Populate official Harbor AgentContext & persist artifact in trial agent logs dir.
            context.n_input_tokens = metrics["prompt_tokens"]
            context.n_cache_tokens = metrics["cached_tokens"]
            context.n_output_tokens = metrics["completion_tokens"]
            context.cost_usd = metrics["cost_usd"]
            context.metadata = {k: v for k, v in metrics.items() if k not in {"ttft_ms_samples", "tps_samples"}}
            (logs_path / "indra_trial_metrics.json").write_text(
                json.dumps(context.metadata, indent=2),
                encoding="utf-8",
            )
            (logs_path / "indra_trace.json").write_text(
                json.dumps(
                    [
                        {
                            "role": m.get("role"),
                            "content": _clip_text(str(m.get("content") or ""), 600),
                            "tool_calls": [((tc.get("function") or {}).get("name")) for tc in (m.get("tool_calls") or [])] if m.get("tool_calls") else [],
                        }
                        for m in messages[-24:]
                    ],
                    indent=2,
                ),
                encoding="utf-8",
            )


class BaselineHarborAgent(IndraHarborAgent):
    """Plain baseline Harbor agent alias (`arm='baseline'`, zero Indra guardrails)."""

    DEFAULT_ARM = "baseline"

    @staticmethod
    def name() -> str:
        return "indra-baseline"


def _discover_cached_tasks() -> dict[str, dict[str, Any]]:
    """Discover downloaded official Harbor tasks under ~/.cache/harbor/tasks with difficulty tiers."""
    cache_dir = Path.home() / ".cache" / "harbor" / "tasks"
    found: dict[str, dict[str, Any]] = {}
    if not cache_dir.is_dir():
        return found
    for toml_p in sorted(cache_dir.rglob("task.toml")):
        tdir = toml_p.parent
        meta = tomllib.loads(toml_p.read_text(encoding="utf-8", errors="replace"))
        md = meta.get("metadata") or {}
        found[tdir.name] = {
            "task_id": tdir.name,
            "path": tdir,
            "difficulty": str(md.get("difficulty") or "unknown").lower(),
            "category": str(md.get("category") or ""),
        }
    return found


def _prune_docker_artifacts() -> None:
    """Remove any leftover exited Harbor trial containers/volumes without touching unrelated host containers."""
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        ps = subprocess.run(
            ["docker", "ps", "-a", "--filter", "status=exited", "--format", "{{.ID}} {{.Names}}"],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=flags,
        )
        for line in (ps.stdout or "").splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2 and any(tok in parts[1].lower() for tok in ("harbor", "fix-git", "cobol", "terminal-bench", "__")):
                subprocess.run(["docker", "rm", "-f", parts[0]], capture_output=True, text=True, timeout=30, creationflags=flags)
    except Exception:
        pass
    try:
        subprocess.run(["docker", "volume", "prune", "-f"], capture_output=True, text=True, timeout=60, creationflags=flags)
    except Exception:
        pass


def _load_trial_metrics(trial_res: Any) -> dict[str, Any]:
    ar = getattr(trial_res, "agent_result", None)
    if ar and isinstance(getattr(ar, "metadata", None), dict) and ar.metadata:
        return dict(ar.metadata)
    uri = getattr(trial_res, "trial_uri", None)
    if uri:
        try:
            p = Path(str(uri).replace("file:///", "").replace("file://", "")) / "agent" / "indra_trial_metrics.json"
            if p.is_file():
                return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _is_trial_pass(trial_res: Any) -> tuple[bool, float]:
    vr = getattr(trial_res, "verifier_result", None)
    rewards = getattr(vr, "rewards", None) if vr else None
    if isinstance(rewards, dict) and rewards:
        val = float(rewards.get("reward") if "reward" in rewards else next(iter(rewards.values())))
        return val >= 1.0 - 1e-9, val
    return False, 0.0


def run_arm_job(
    *,
    arm: str,
    task_ids: list[str],
    provider: str,
    model: str,
    base_url: str | None,
    api_key_env: str | None,
    jobs_dir: Path,
    state_db: Path,
    n_concurrent: int = 1,
    max_turns: int = 16,
    trial_timeout: float = 360.0,
    skeptic_model: str | None = None,
) -> dict[str, Any]:
    """Run one full arm inside official Harbor Docker containers and return structured stats."""
    cached = _discover_cached_tasks()
    tasks_cfg: list[TaskConfig] = []
    datasets_cfg: list[DatasetConfig] = []
    uncached_names: list[str] = []

    for tid in task_ids:
        if tid in cached:
            tasks_cfg.append(TaskConfig(path=cached[tid]["path"], source=f"{OFFICIAL_DATASET_NAME}@{OFFICIAL_DATASET_VERSION}"))
        else:
            uncached_names.append(tid)

    if uncached_names:
        datasets_cfg.append(
            DatasetConfig(
                name=OFFICIAL_DATASET_NAME,
                version=OFFICIAL_DATASET_VERSION,
                task_names=uncached_names,
            )
        )

    # Ensure Harbor git clones on Windows verify TLS using certifi when fetching uncached tasks.
    try:
        import certifi

        ca_path = certifi.where().replace("\\", "/")
        os.environ.setdefault("GIT_CONFIG_COUNT", "2")
        os.environ.setdefault("GIT_CONFIG_KEY_0", "http.sslBackend")
        os.environ.setdefault("GIT_CONFIG_VALUE_0", "openssl")
        os.environ.setdefault("GIT_CONFIG_KEY_1", "http.sslCAInfo")
        os.environ.setdefault("GIT_CONFIG_VALUE_1", ca_path)
    except Exception:
        pass

    run_id = f"tbench_{arm}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
    agent_cls = IndraHarborAgent if arm == "indra" else BaselineHarborAgent
    job_cfg = JobConfig(
        job_name=run_id,
        jobs_dir=jobs_dir,
        n_concurrent_trials=max(1, int(n_concurrent)),
        quiet=True,
        environment=EnvironmentConfig(
            type=EnvironmentType.DOCKER,
            force_build=False,
            delete=True,
        ),
        agents=[
            AgentConfig(
                import_path=f"scripts.indra_tbench_agent:{agent_cls.__name__}",
                model_name=model,
                override_timeout_sec=float(trial_timeout) if trial_timeout and trial_timeout > 0 else None,
                kwargs={
                    "arm": arm,
                    "provider": provider,
                    "endpoint_url": base_url or "",
                    "api_key_env": api_key_env or "",
                    "max_turns": max_turns,
                    "db_path": str(state_db),
                    "run_id": run_id,
                    "skeptic_model": skeptic_model or "",
                },
            )
        ],
        tasks=tasks_cfg,
        datasets=datasets_cfg,
    )

    async def _run_job() -> Any:
        job = await Job.create(job_cfg)
        return await job.run()

    if sys.platform == "win32":
        job_res = asyncio.run(_run_job(), loop_factory=asyncio.ProactorEventLoop)
    else:
        job_res = asyncio.run(_run_job())

    _prune_docker_artifacts()

    rows: list[dict[str, Any]] = []
    for tr in job_res.trial_results:
        passed, reward = _is_trial_pass(tr)
        tname = str(tr.task_name)
        meta = _load_trial_metrics(tr)
        exc_info = getattr(tr, "exception_info", None)
        exc_msg = str(getattr(exc_info, "exception_type", "") or "") + (
            f": {getattr(exc_info, 'exception_message', '')}" if exc_info else ""
        )
        rows.append(
            {
                "task_id": tname,
                "difficulty": cached.get(tname, {}).get("difficulty", "unknown"),
                "category": cached.get(tname, {}).get("category", ""),
                "passed": passed,
                "reward": reward,
                "exception": exc_msg[:240] if exc_msg else "",
                "turns": int(meta.get("turns") or 0),
                "tool_calls": int(meta.get("tool_calls") or 0),
                "tool_errors": int(meta.get("tool_errors") or 0),
                "payload_dropped": int(meta.get("payload_dropped") or 0),
                "circuit_trips": int(meta.get("circuit_trips") or 0),
                "skeptic_catches": int(meta.get("skeptic_catches") or 0),
                "auto_fix_triggered": int(meta.get("auto_fix_triggered") or 0),
                "auto_fix_resolved": int(meta.get("auto_fix_resolved") or 0),
                "skeptic_verdict": str(meta.get("skeptic_verdict") or ("SKIPPED" if arm == "baseline" else "UNKNOWN")),
                "museum_recalled": int(meta.get("museum_recalled") or 0),
                "museum_prevented": int(meta.get("museum_prevented") or 0),
                "prompt_tokens": int(meta.get("prompt_tokens") or 0),
                "cached_tokens": int(meta.get("cached_tokens") or 0),
                "completion_tokens": int(meta.get("completion_tokens") or 0),
                "avg_ttft_ms": float(meta.get("avg_ttft_ms") or 0.0),
                "avg_tokens_per_sec": float(meta.get("avg_tokens_per_sec") or 0.0),
                "cost_usd": float(meta.get("cost_usd") or 0.0),
                "duration_sec": float(meta.get("duration_sec") or 0.0),
                "resolved_upstream_models": list(meta.get("resolved_upstream_models") or []),
            }
        )

    n = len(rows)
    passed_count = sum(1 for r in rows if r["passed"])
    ttft_vals = [r["avg_ttft_ms"] for r in rows if r["avg_ttft_ms"] > 0]
    tps_vals = [r["avg_tokens_per_sec"] for r in rows if r["avg_tokens_per_sec"] > 0]
    museum_summary = get_failure_museum_summary(db_path=state_db) if arm == "indra" and state_db.is_file() else {}

    summary = {
        "arm": arm,
        "tasks_total": n,
        "tasks_passed": passed_count,
        "resolve_rate_pct": round((passed_count / n) * 100.0, 2) if n else 0.0,
        "tool_errors": sum(r["tool_errors"] for r in rows),
        "payload_dropped": sum(r["payload_dropped"] for r in rows),
        "circuit_trips": sum(r["circuit_trips"] for r in rows),
        "skeptic_catches": sum(r["skeptic_catches"] for r in rows),
        "auto_fix_triggered": sum(r["auto_fix_triggered"] for r in rows),
        "auto_fix_resolved": sum(r["auto_fix_resolved"] for r in rows),
        "museum_preventions": int(museum_summary.get("total_prevented") or sum(r["museum_prevented"] for r in rows)),
        "prompt_tokens": sum(r["prompt_tokens"] for r in rows),
        "cached_tokens": sum(r["cached_tokens"] for r in rows),
        "completion_tokens": sum(r["completion_tokens"] for r in rows),
        "avg_ttft_ms": round(sum(ttft_vals) / len(ttft_vals), 2) if ttft_vals else 0.0,
        "avg_tokens_per_sec": round(sum(tps_vals) / len(tps_vals), 2) if tps_vals else 0.0,
        "cost_usd": round(sum(r["cost_usd"] for r in rows), 6),
        "upstream_models_observed": sorted({m for r in rows for m in r["resolved_upstream_models"]}),
        "museum_summary": {k: v for k, v in museum_summary.items() if k != "lessons"},
    }
    return {"summary": summary, "trials": rows, "job_id": str(job_res.id)}


def render_markdown_report(report: dict[str, Any], reproduce_cmd: str, full_cmd: str) -> str:
    """Render plain-ASCII Markdown benchmark report from official Harbor run results."""
    arms = report.get("arms") or {}
    base_sum = (arms.get("baseline") or {}).get("summary")
    indra_sum = (arms.get("indra") or {}).get("summary")
    lines = [
        "# Official Terminal-Bench (Harbor) Evaluation Report",
        "",
        f"- Generated (UTC): {report['generated_at']}",
        f"- Official Dataset: {report['dataset']} ({report['dataset_total_tasks']} tasks in registry)",
        f"- Stage Evaluated: {report['stage']} ({len(report['tasks'])} tasks)",
        f"- Harbor Version: {report['harbor_version']}",
        f"- Provider: {report['provider']} ({report['base_url']})",
        f"- Model ID: {report['model']}",
        f"- Grading Policy: Official hidden Terminal-Bench verifier (`reward >= 1.0`, strict all-tests-pass, zero partial credit)",
        "",
        "## Head-to-Head Ablation Summary",
        "",
    ]

    if base_sum and indra_sum:
        lines.extend(
            [
                "| Metric | Baseline (`--arm baseline`) | Indra Harness (`--arm indra`) | Delta |",
                "| --- | ---: | ---: | ---: |",
                f"| Resolve Rate (%) | {base_sum['tasks_passed']}/{base_sum['tasks_total']} ({base_sum['resolve_rate_pct']}%) | {indra_sum['tasks_passed']}/{indra_sum['tasks_total']} ({indra_sum['resolve_rate_pct']}%) | {round(indra_sum['resolve_rate_pct'] - base_sum['resolve_rate_pct'], 2):+.2f}% |",
                f"| Tool Errors | {base_sum['tool_errors']} | {indra_sum['tool_errors']} | {indra_sum['tool_errors'] - base_sum['tool_errors']:+d} |",
                f"| CircuitBreaker Trips | {base_sum['circuit_trips']} | {indra_sum['circuit_trips']} | {indra_sum['circuit_trips'] - base_sum['circuit_trips']:+d} |",
                f"| Skeptic Catches / Auto-Fixes | {base_sum['skeptic_catches']} / {base_sum['auto_fix_triggered']} | {indra_sum['skeptic_catches']} / {indra_sum['auto_fix_triggered']} ({indra_sum['auto_fix_resolved']} resolved) | - |",
                f"| Failure Museum Preventions | {base_sum['museum_preventions']} | {indra_sum['museum_preventions']} | {indra_sum['museum_preventions'] - base_sum['museum_preventions']:+d} |",
                f"| Prompt Tokens | {base_sum['prompt_tokens']} | {indra_sum['prompt_tokens']} | {indra_sum['prompt_tokens'] - base_sum['prompt_tokens']:+d} |",
                f"| Cached Tokens | {base_sum['cached_tokens']} | {indra_sum['cached_tokens']} | {indra_sum['cached_tokens'] - base_sum['cached_tokens']:+d} |",
                f"| Completion Tokens | {base_sum['completion_tokens']} | {indra_sum['completion_tokens']} | {indra_sum['completion_tokens'] - base_sum['completion_tokens']:+d} |",
                f"| Avg TTFT (ms) | {base_sum['avg_ttft_ms']} | {indra_sum['avg_ttft_ms']} | {round(indra_sum['avg_ttft_ms'] - base_sum['avg_ttft_ms'], 2):+.2f} |",
                f"| Avg Speed (tok/s) | {base_sum['avg_tokens_per_sec']} | {indra_sum['avg_tokens_per_sec']} | {round(indra_sum['avg_tokens_per_sec'] - base_sum['avg_tokens_per_sec'], 2):+.2f} |",
                f"| Total Cost ($) | ${base_sum['cost_usd']:.6f} | ${indra_sum['cost_usd']:.6f} | ${indra_sum['cost_usd'] - base_sum['cost_usd']:+.6f} |",
            ]
        )
    elif indra_sum:
        lines.extend(
            [
                "| Metric | Indra Harness (`--arm indra`) |",
                "| --- | ---: |",
                f"| Resolve Rate (%) | {indra_sum['tasks_passed']}/{indra_sum['tasks_total']} ({indra_sum['resolve_rate_pct']}%) |",
                f"| Tool Errors | {indra_sum['tool_errors']} |",
                f"| CircuitBreaker Trips | {indra_sum['circuit_trips']} |",
                f"| Skeptic Catches / Auto-Fixes | {indra_sum['skeptic_catches']} / {indra_sum['auto_fix_triggered']} ({indra_sum['auto_fix_resolved']} resolved) |",
                f"| Failure Museum Preventions | {indra_sum['museum_preventions']} |",
                f"| Tokens (Prompt / Cached / Completion) | {indra_sum['prompt_tokens']} / {indra_sum['cached_tokens']} / {indra_sum['completion_tokens']} |",
                f"| Avg TTFT (ms) / Speed (tok/s) | {indra_sum['avg_ttft_ms']} ms / {indra_sum['avg_tokens_per_sec']} tok/s |",
                f"| Total Cost ($) | ${indra_sum['cost_usd']:.6f} |",
            ]
        )

    lines.extend(["", "## Per-Task Official Verifier Breakdown", ""])
    if base_sum and indra_sum:
        base_map = {r["task_id"]: r for r in arms["baseline"]["trials"]}
        indra_map = {r["task_id"]: r for r in arms["indra"]["trials"]}
        lines.extend(
            [
                "| Task ID | Difficulty | Baseline Verifier | Indra Verifier | Indra Tool Errors | Breaker Trips | Skeptic Verdict | Indra tok/s |",
                "| --- | --- | --- | --- | ---: | ---: | --- | ---: |",
            ]
        )
        for item in report["tasks"]:
            tid = item["task_id"]
            b = base_map.get(tid, {})
            ind = indra_map.get(tid, {})
            b_status = "PASS" if b.get("passed") else ("ERROR" if b.get("exception") else "FAIL")
            i_status = "PASS" if ind.get("passed") else ("ERROR" if ind.get("exception") else "FAIL")
            lines.append(
                f"| {tid} | {item['difficulty']} | {b_status} | {i_status} | {ind.get('tool_errors', 0)} | {ind.get('circuit_trips', 0)} | {ind.get('skeptic_verdict', '-')} | {ind.get('avg_tokens_per_sec', 0.0)} |"
            )
    else:
        only_arm = indra_sum and "indra" or "baseline"
        lines.extend(
            [
                f"| Task ID | Difficulty | {only_arm.title()} Verifier | Turns | Tool Errors | Breaker Trips | Skeptic Verdict | tok/s |",
                "| --- | --- | --- | ---: | ---: | ---: | --- | ---: |",
            ]
        )
        for r in arms[only_arm]["trials"]:
            st = "PASS" if r.get("passed") else ("ERROR" if r.get("exception") else "FAIL")
            lines.append(
                f"| {r['task_id']} | {r['difficulty']} | {st} | {r['turns']} | {r['tool_errors']} | {r['circuit_trips']} | {r['skeptic_verdict']} | {r['avg_tokens_per_sec']} |"
            )

    lines.extend(
        [
            "",
            "## Reproducibility Commands",
            "",
            "Reproduce this run (set your API key env var first, e.g. `FREEAI_API_KEY` or `FIREWORKS_API_KEY`):",
            "",
            "```powershell",
            reproduce_cmd,
            "```",
            "",
            f"Scale to all {report['dataset_total_tasks']} official `terminal-bench@2.0` tasks:",
            "",
            "```powershell",
            full_cmd,
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Official Harbor Terminal-Bench Docker evaluation for Indra Harness.")
    parser.add_argument("--arm", choices=["baseline", "indra", "both"], default="indra")
    parser.add_argument("--provider", default="freeai", help="Provider ID: freeai, requesty, openrouter, fireworks, or custom.")
    parser.add_argument("--model", default=None, help="Exact model ID (e.g. auto/coding:free).")
    parser.add_argument("--base-url", default=None, help="Optional OpenAI-compatible base URL override.")
    parser.add_argument("--api-key-env", default=None, help="Environment variable holding the API key.")
    parser.add_argument("--skeptic-model", default=None, help="Optional Skeptic model override (defaults to exact same model).")
    parser.add_argument("--tasks", default=None, help="Comma-separated official Terminal-Bench task IDs.")
    parser.add_argument("--limit", type=int, default=None, help="Run first N official tasks.")
    parser.add_argument("--stage", choices=["smoke", "stage2", "custom"], default="custom")
    parser.add_argument("--all", action="store_true", help="Evaluate all official tasks in terminal-bench@2.0 (89 tasks).")
    parser.add_argument("--n-concurrent", type=int, default=1, help="Concurrent Harbor containers (default 1).")
    parser.add_argument("--max-turns", type=int, default=16, help="Max Builder turns per task (default 16).")
    parser.add_argument("--trial-timeout", type=float, default=360.0, help="Agent timeout per trial in seconds (default 360).")
    parser.add_argument("--jobs-dir", default=None, help="Host jobs directory outside OneDrive (default: %TEMP%/indra-harbor-jobs).")
    args = parser.parse_args(argv)

    cached = _discover_cached_tasks()
    if args.all:
        task_ids = sorted(cached.keys())
        stage_label = f"full_{len(task_ids)}"
    elif args.tasks:
        task_ids = [t.strip() for t in args.tasks.split(",") if t.strip()]
        stage_label = args.stage if args.stage != "custom" else f"custom_{len(task_ids)}"
    elif args.stage == "smoke":
        task_ids = list(STAGE1_SMOKE_TASKS)
        stage_label = "stage1_smoke"
    elif args.stage == "stage2":
        task_ids = list(STAGE2_ABLATION_TASKS)
        stage_label = "stage2_head_to_head_10"
    else:
        task_ids = list(STAGE1_SMOKE_TASKS)
        stage_label = "stage1_smoke"

    if args.limit is not None and args.limit > 0:
        task_ids = task_ids[: args.limit]

    conn = resolve_endpoint_config(
        provider=args.provider,
        model=args.model,
        base_url=args.base_url,
        api_key_env=args.api_key_env,
    )
    if not conn.get("api_key") or not conn.get("base_url") or not conn.get("model"):
        print(
            json.dumps(
                {
                    "error": "Missing live provider credentials or model",
                    "provider": args.provider,
                    "has_base_url": bool(conn.get("base_url")),
                    "has_model": bool(conn.get("model")),
                    "has_api_key": bool(conn.get("api_key")),
                },
                indent=2,
            ),
            file=sys.stderr,
        )
        return 2

    jobs_dir = Path(args.jobs_dir) if args.jobs_dir else (Path(tempfile.gettempdir()) / "indra-harbor-jobs")
    jobs_dir.mkdir(parents=True, exist_ok=True)
    db_root = jobs_dir / f"state_{uuid.uuid4().hex[:8]}"
    db_root.mkdir(parents=True, exist_ok=True)

    run_arms = ["baseline", "indra"] if args.arm == "both" else [args.arm]
    arm_results: dict[str, Any] = {}
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

    import harbor

    task_csv = ",".join(task_ids)
    reproduce_cmd = (
        f".\\.tbench-venv\\Scripts\\python.exe scripts\\indra_tbench_agent.py "
        f"--arm {args.arm} --provider {conn['provider']} --model {conn['model']} "
        f"--tasks {task_csv} --n-concurrent {args.n_concurrent}"
    )
    full_cmd = (
        f".\\.tbench-venv\\Scripts\\python.exe scripts\\indra_tbench_agent.py "
        f"--arm both --provider {conn['provider']} --model {conn['model']} --all --n-concurrent 1"
    )

    def _emit_report() -> None:
        report: dict[str, Any] = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "dataset": f"{OFFICIAL_DATASET_NAME}@{OFFICIAL_DATASET_VERSION}",
            "dataset_total_tasks": len(cached) or 89,
            "harbor_version": getattr(harbor, "__version__", "0.28.0"),
            "stage": stage_label,
            "provider": conn["provider"],
            "base_url": conn["base_url"],
            "model": conn["model"],
            "tasks": [
                {
                    "task_id": tid,
                    "difficulty": cached.get(tid, {}).get("difficulty", "unknown"),
                    "category": cached.get(tid, {}).get("category", ""),
                }
                for tid in task_ids
            ],
            "arms": arm_results,
        }
        md_text = render_markdown_report(report, reproduce_cmd, full_cmd)
        for out_dir in (WORKSPACE_ROOT / "outputs", ROOT / "outputs"):
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "OFFICIAL_TBENCH_RESULTS.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            (out_dir / "OFFICIAL_TBENCH_REPORT.md").write_text(md_text, encoding="utf-8")

    for arm_name in run_arms:
        state_db = db_root / f"tbench_{arm_name}.db"
        arm_results[arm_name] = run_arm_job(
            arm=arm_name,
            task_ids=task_ids,
            provider=conn["provider"],
            model=conn["model"],
            base_url=conn["base_url"],
            api_key_env=args.api_key_env,
            jobs_dir=jobs_dir,
            state_db=state_db,
            n_concurrent=args.n_concurrent,
            max_turns=args.max_turns,
            trial_timeout=args.trial_timeout,
            skeptic_model=args.skeptic_model,
        )
        _emit_report()

    print(json.dumps({k: v["summary"] for k, v in arm_results.items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
