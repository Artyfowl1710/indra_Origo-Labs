"""Friction telemetry (Phase 2): read state.db, rank real friction. READ-ONLY.

Findings (no prompt text beyond bounded tool names/categories):
- repeated_tool_failures: tool_name x failure category counts from messages
- slow_sessions: sessions by api_call_count / tool_call_count / tokens
- expensive_sessions: estimated_cost_usd from session_model_usage
- tool_mix: most-used tools (candidates for local routing when read-only)
- missing_files: tool errors mentioning missing paths (bounded scan)
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

def _connect(db_path):
    uri = f"file:{Path(db_path).as_posix()}?mode=ro"
    return sqlite3.connect(uri, uri=True)

def _tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

def scan_state_db(db_path) -> dict[str, Any]:
    conn = _connect(db_path)
    try:
        return _scan_body(conn, db_path)
    finally:
        conn.close()


def _scan_body(conn, db_path) -> dict[str, Any]:
    tables = _tables(conn)
    report: dict[str, Any] = {"db": str(db_path), "tables_present": sorted(tables & {"sessions", "messages", "session_model_usage"})}
    if "sessions" in tables:
        report["session_count"] = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        report["top_sessions_by_tools"] = [
            {"id": r[0], "model": r[1], "tool_calls": r[2], "messages": r[3]}
            for r in conn.execute(
                "SELECT id, model, tool_call_count, message_count FROM sessions "
                "ORDER BY tool_call_count DESC LIMIT 10")]
        report["models"] = [
            {"model": r[0], "sessions": r[1]}
            for r in conn.execute("SELECT model, COUNT(*) FROM sessions GROUP BY model ORDER BY 2 DESC LIMIT 10")]
    if "messages" in tables:
        report["message_count"] = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        tools = Counter(); fails = Counter()
        for (raw,) in conn.execute("SELECT tool_calls FROM messages WHERE tool_calls IS NOT NULL LIMIT 5000"):
            try: calls = json.loads(raw)
            except Exception: continue
            if isinstance(calls, dict): calls = [calls]
            if not isinstance(calls, list): continue
            for c in calls:
                fn = c.get("function") if isinstance(c, dict) else None
                name = (fn or {}).get("name") or c.get("name") if isinstance(c, dict) else None
                if name: tools[name] += 1
        # failure signal: tool-role messages whose content contains error markers
        for (content,) in conn.execute(
                "SELECT content FROM messages WHERE role='tool' LIMIT 5000"):
            if not content: continue
            low = content[:2000].lower()
            if '"error"' in low or "circuit_open" in low or "payload_dropped" in low or "missing required" in low:
                fails["tool_error_messages"] += 1
            if "circuit_open" in low: fails["circuit_open"] += 1
            if "payload_dropped" in low: fails["payload_dropped"] += 1
        report["tool_mix_top10"] = tools.most_common(10)
        report["failure_signals"] = dict(fails)
    if "session_model_usage" in tables:
        report["usage_rows"] = conn.execute("SELECT COUNT(*) FROM session_model_usage").fetchone()[0]
        report["top_cost_sessions"] = [
            {"session": r[0], "model": r[1], "in_tok": r[2], "out_tok": r[3], "est_cost": r[4], "calls": r[5]}
            for r in conn.execute(
                "SELECT session_id, model, input_tokens, output_tokens, estimated_cost_usd, api_call_count "
                "FROM session_model_usage ORDER BY estimated_cost_usd DESC LIMIT 10")]
        tot = conn.execute("SELECT COALESCE(SUM(estimated_cost_usd),0), COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0) FROM session_model_usage").fetchone()
        report["usage_totals"] = {"est_cost_usd": tot[0], "input_tokens": tot[1], "output_tokens": tot[2]}
    return report

def rank_findings(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Turn raw scan into ranked, human-readable friction findings (max 5..n)."""
    out = []
    ts = report.get("top_sessions_by_tools") or []
    if ts and (ts[0].get("tool_calls") or 0) >= 20:
        out.append({"id": "heavy_sessions", "severity": "high",
                    "title": f"Heaviest session used {ts[0]['tool_calls']} tool calls ({ts[0]['id']})",
                    "evidence": ts[:3],
                    "why": "Long tool chains usually mean retries/chunking pain — Phase 1 breaker + payload hints target this."})
    fs = report.get("failure_signals") or {}
    if fs.get("tool_error_messages"):
        out.append({"id": "tool_errors", "severity": "high" if fs["tool_error_messages"] >= 50 else "medium",
                    "title": f"{fs['tool_error_messages']} tool-result messages contain errors",
                    "evidence": fs,
                    "why": "Dominant friction class; route candidates: payload validation (done P1), local read-only workers."})
    uc = report.get("usage_totals") or {}
    if (uc.get("est_cost_usd") or 0) > 0:
        out.append({"id": "cloud_cost", "severity": "medium",
                    "title": f"Recorded cloud spend ${uc.get('est_cost_usd')} ({uc.get('input_tokens')} in / {uc.get('output_tokens')} out tokens)",
                    "evidence": report.get("top_cost_sessions", [])[:3],
                    "why": "Read-only/short tasks in tool_mix may be routable to local Ollama/Qwen at $0 marginal cost."})
    tm = report.get("tool_mix_top10") or []
    ro = {"read_file", "list_files", "search_files", "skills_list", "skill_view", "terminal"}
    ro_tools = [(n, c) for n, c in tm if n in ro]
    if ro_tools:
        out.append({"id": "local_routing_candidates", "severity": "medium",
                    "title": f"Read-only tools dominate mix: {ro_tools[:4]}",
                    "evidence": ro_tools,
                    "why": "Safe class for local-model subagents (Phase 3) — keeps cloud tokens for synthesis only."})
    models = report.get("models") or []
    if len(models) > 1:
        out.append({"id": "model_sprawl", "severity": "low",
                    "title": f"{len(models)} models in use: {[m['model'] for m in models[:4]]}",
                    "evidence": models[:4],
                    "why": "Consolidating defaults reduces config/cache surprises; pin per-profile-task beyond P1 scope."})
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(out, key=lambda f: order.get(f["severity"], 3))
