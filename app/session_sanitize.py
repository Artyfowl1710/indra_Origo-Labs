"""Provider-neutral history sanitizer (Phase 4A).

Strips foreign reasoning payloads so a conversation can resume/switch models
safely: thinking-model A -> thinking-model B must never replay A's signatures,
and thinking -> non-thinking must never send reasoning fields the target
rejects. Pure functions; no I/O. Orphan tool-call tails are closed/dropped
with provider-neutral notices (never synthetic success).
"""
from __future__ import annotations

import copy
import re
from typing import Any

_REASONING_KEYS = ("reasoning", "reasoning_content", "reasoning_details")
_THINKING_PART_TYPES = {"thinking", "reasoning", "redacted_thinking"}
_THINK_BLOCK_RE = re.compile(r"<(think|thinking|thought|reasoning|REASONING_SCRATCHPAD)>.*?</\1>", re.DOTALL | re.IGNORECASE)
_UNTERMINATED_THINK_RE = re.compile(r"<(think|thinking|thought|reasoning)\b[^>]*>.*$", re.DOTALL | re.IGNORECASE)


def strip_foreign_reasoning(messages: list, *, drop_think_blocks: bool = True) -> list:
    """Deep-copy messages with reasoning keys/parts removed. Never mutates input."""
    out = []
    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        m = copy.deepcopy(msg)
        for k in _REASONING_KEYS:
            m.pop(k, None)
        content = m.get("content")
        if isinstance(content, list):
            kept = [p for p in content if not (isinstance(p, dict) and str(p.get("type") or "").strip().lower() in _THINKING_PART_TYPES)]
            if kept:
                m["content"] = kept
            else:
                m["content"] = ""
        elif isinstance(content, str) and drop_think_blocks:
            m["content"] = _UNTERMINATED_THINK_RE.sub("", _THINK_BLOCK_RE.sub("", content))
        out.append(m)
    return out


def close_or_drop_orphan_tool_calls(messages: list) -> list:
    """Close dangling assistant->tool tails with neutral notices; drop stray tool msgs.

    Mirrors replay_cleanup policy: read-only interrupted calls are dropped with
    their results; side-effecting calls keep results rewritten as UNKNOWN-effect
    notices so the model inspects state before retrying. Pure copy; input intact.
    """
    cleaned: list = []
    i, n = 0, len(messages or [])
    msgs = messages or []
    while i < n:
        msg = msgs[i]
        if isinstance(msg, dict) and msg.get("role") == "assistant" and msg.get("tool_calls"):
            j = i + 1
            while j < n and isinstance(msgs[j], dict) and msgs[j].get("role") == "tool":
                j += 1
            calls = msg.get("tool_calls") or []
            answered = {str((t or {}).get("tool_call_id") or "") for t in msgs[i+1:j]}
            unanswered = [c for c in calls if str((c or {}).get("id") or (c or {}).get("call_id") or "") not in answered]
            if unanswered:
                # Close the tail: keep answered results, append neutral stubs for the rest.
                cleaned.append(copy.deepcopy(msg))
                for t in msgs[i+1:j]:
                    cleaned.append(copy.deepcopy(t))
                for c in unanswered:
                    cid = str((c or {}).get("id") or (c or {}).get("call_id") or "")
                    fname = str(((c or {}).get("function") or {}).get("name") or "tool")
                    cleaned.append({"role": "tool", "tool_call_id": cid,
                                    "content": f"[Orphan recovery: {fname} may have executed before interruption; effect UNKNOWN. Inspect current state before retrying.]"})
            else:
                cleaned.append(copy.deepcopy(msg))
                cleaned.extend(copy.deepcopy(t) for t in msgs[i+1:j])
            i = j
            continue
        if isinstance(msg, dict) and msg.get("role") == "tool":
            i += 1  # stray tool result with no preceding call: drop
            continue
        cleaned.append(copy.deepcopy(msg))
        i += 1
    # Drop empty tool_calls arrays (strict providers 400 on them).
    for m in cleaned:
        if m.get("tool_calls") == []:
            m.pop("tool_calls", None)
    return cleaned


def prepare_history_for_model(messages: list, *, supports_reasoning: bool, on_switch_or_hydrate: bool = False) -> list:
    """Apply stripping when target cannot reason OR on any switch/hydrate boundary."""
    if supports_reasoning and not on_switch_or_hydrate:
        return copy.deepcopy(messages or [])
    stripped = strip_foreign_reasoning(messages or [])
    return close_or_drop_orphan_tool_calls(stripped)
