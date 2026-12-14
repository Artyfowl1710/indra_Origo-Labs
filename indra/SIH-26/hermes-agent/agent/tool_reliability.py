"""Tool-call reliability: payload validation, schema-diff errors, chunking hints,
and a per-session circuit breaker for repeated identical failures.

Phase 1 (Indra Harness HQ). Pure stdlib; no registry import at module load so
unit tests can exercise it without booting tool discovery.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from typing import Any, Dict, List, Optional, Tuple

CHUNK_HINT = (
    "Large payload likely dropped or truncated in transit. Split the work: "
    "(1) write part 1 now (<=8000 chars), (2) append the remaining parts in "
    "<=8000-char chunks via execute_code (Path.write_text / open('a')), "
    "(3) print the byte count after each append and verify total size on disk "
    "before claiming success."
)

def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default

def arg_warn_bytes() -> int:
    return max(1024, _int_env("INDRA_TOOL_ARG_WARN_BYTES", 24000))

def breaker_threshold() -> int:
    return max(1, _int_env("INDRA_TOOL_BREAKER_THRESHOLD", 2))

def params_of(schema: Optional[dict]) -> dict:
    """OpenAI function schema -> parameters dict (tolerates wrappers)."""
    if not isinstance(schema, dict):
        return {}
    fn = schema.get("function") if isinstance(schema.get("function"), dict) else schema
    params = fn.get("parameters") if isinstance(fn, dict) else None
    return params if isinstance(params, dict) else {}

def schema_diff(schema: Optional[dict], args: Any) -> dict:
    params = params_of(schema)
    required = list(params.get("required") or [])
    allowed = sorted((params.get("properties") or {}).keys())
    received = sorted(args.keys()) if isinstance(args, dict) else []
    return {
        "expected_required": required,
        "expected_allowed": allowed,
        "received_keys": received,
        "missing": [k for k in required if not (isinstance(args, dict) and k in args)],
        "unexpected": [k for k in received if allowed and k not in allowed],
        "received_sizes": {k: len(str(args[k])) for k in received} if isinstance(args, dict) else {},
    }

def validate_payload(tool_name: str, args: Any, schema: Optional[dict]) -> Optional[dict]:
    """Return structured error dict if payload is hollow/invalid, else None.

    Catches the dropped-argument failure mode *before* execution so a hollow
    call never burns a full model turn executing a no-op.
    """
    params = params_of(schema)
    required = list(params.get("required") or [])
    if not isinstance(args, dict):
        return {
            "error": f"Tool '{tool_name}' arguments must be a JSON object, got {type(args).__name__}.",
            "code": "payload_not_object", "tool": tool_name,
            "schema_diff": schema_diff(schema, args),
            "hint": CHUNK_HINT if required else "Re-emit the call with a JSON object matching the schema.",
        }
    missing = [k for k in required if k not in args]
    empty = [k for k in required if k in args and (args[k] in (None, "", {}, []) or (isinstance(args[k], str) and not args[k].strip()))]
    problems = []
    if missing:
        problems.append(f"missing required field(s): {', '.join(missing)}")
    if empty:
        problems.append(f"empty required field(s): {', '.join(empty)}")
    if not problems:
        return None
    return {
        "error": f"Tool '{tool_name}' payload invalid — " + "; ".join(problems) + ". Call was NOT executed.",
        "code": "payload_dropped" if missing else "payload_empty",
        "tool": tool_name,
        "schema_diff": schema_diff(schema, args),
        "hint": CHUNK_HINT,
    }

def fingerprint(tool_name: str, args: Any) -> str:
    """Stable fingerprint of a call shape (values summarized, not stored)."""
    try:
        shapes = {}
        if isinstance(args, dict):
            shapes = {k: (type(v).__name__, len(v) if hasattr(v, "__len__") else 0) for k, v in sorted(args.items())}
        raw = json.dumps({"tool": tool_name, "shapes": shapes}, sort_keys=True, default=str)
    except (TypeError, ValueError):
        raw = f"{tool_name}:{type(args).__name__}"
    return hashlib.sha256(raw.encode("utf-8", "ignore")).hexdigest()[:16]

class CircuitBreaker:
    """After N identical failures for the same call fingerprint, short-circuit
    with a remediation result instead of executing again. Any success resets."""

    FAILURE_CATEGORIES = {"invalid_tool_call", "tool_error", "tool_exception", "payload_dropped", "payload_empty"}

    def __init__(self, threshold: Optional[int] = None):
        self.threshold = threshold if threshold is not None else breaker_threshold()
        self._lock = threading.Lock()
        self._counts: Dict[str, int] = {}
        self._trips = 0

    def check(self, tool_name: str, args: Any) -> Optional[dict]:
        fp = fingerprint(tool_name, args)
        with self._lock:
            count = self._counts.get(fp, 0)
        if count >= self.threshold:
            self._trips += 1
            return {
                "error": (
                    f"Circuit breaker open for '{tool_name}': {count} identical failures already recorded "
                    f"for this exact call shape (fingerprint {fp}). Execution skipped — change strategy instead of retrying unchanged."
                ),
                "code": "circuit_open", "tool": tool_name, "fingerprint": fp,
                "identical_failures": count,
                "hint": CHUNK_HINT + " If the call is genuinely correct now, vary one argument (e.g. split the payload) to reset the breaker.",
            }
        return None

    def record(self, tool_name: str, args: Any, category: str) -> None:
        fp = fingerprint(tool_name, args)
        with self._lock:
            if category in self.FAILURE_CATEGORIES:
                self._counts[fp] = self._counts.get(fp, 0) + 1
            elif category == "ok":
                self._counts.pop(fp, None)

    @property
    def trips(self) -> int:
        return self._trips

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()

# Per-session breakers, keyed by session/task id. Bounded to avoid leaks.
_breakers: Dict[str, CircuitBreaker] = {}
_breakers_lock = threading.Lock()
_MAX_BREAKERS = 512

def breaker_for(key: Optional[str]) -> CircuitBreaker:
    k = key or "_default"
    with _breakers_lock:
        cb = _breakers.get(k)
        if cb is None:
            if len(_breakers) >= _MAX_BREAKERS:
                _breakers.clear()
            cb = CircuitBreaker()
            _breakers[k] = cb
        return cb

def payload_size_bytes(args: Any) -> int:
    try:
        return len(json.dumps(args, ensure_ascii=False, default=str).encode("utf-8", "ignore"))
    except (TypeError, ValueError):
        return 0
