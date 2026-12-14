"""Living Failure Museum & Prevention Counter (Phase 5, Component 4).

Stores compact, structured runtime lessons in state.db (failure_museum table),
captures tool/breaker/policy/skeptic incidents automatically, recalls top
matching guardrails before task execution, and credits verified preventions +
estimated seconds saved when a task completes without repeating the signature.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .fireworks_nexus import open_state_db


ALLOWED_CATEGORIES = {"tool_error", "circuit_trip", "skeptic_catch", "policy_block"}
_CATEGORY_ALIASES = {
    "circuit_open": "circuit_trip",
    "breaker_trip": "circuit_trip",
    "payload_dropped": "tool_error",
    "invalid_tool_call": "tool_error",
    "tool_timeout": "tool_error",
    "needs_fix": "skeptic_catch",
    "abstain": "skeptic_catch",
    "permission_denied": "policy_block",
    "rag_denied": "policy_block",
}
_SECONDS_BY_CATEGORY = {
    "tool_error": 35,
    "circuit_trip": 60,
    "skeptic_catch": 90,
    "policy_block": 30,
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_category(category: str) -> str:
    low = str(category or "tool_error").strip().lower()
    if low in ALLOWED_CATEGORIES:
        return low
    return _CATEGORY_ALIASES.get(low, "tool_error")


def _extract_keywords(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9_]{2,32}", (text or "").lower())
    seen: list[str] = []
    stop = {"the", "and", "for", "with", "this", "that", "from", "into", "when", "then", "not", "error", "failed"}
    for t in tokens:
        if t not in stop and t not in seen:
            seen.append(t)
        if len(seen) >= 24:
            break
    return seen


def ensure_failure_museum_table(conn: sqlite3.Connection) -> None:
    """Gentle idempotent migration for the failure_museum table."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS failure_museum (
            id TEXT PRIMARY KEY,
            signature TEXT UNIQUE NOT NULL,
            category TEXT NOT NULL CHECK(category IN ('tool_error','circuit_trip','skeptic_catch','policy_block')),
            root_cause TEXT NOT NULL,
            fix_rule TEXT NOT NULL,
            keywords TEXT NOT NULL DEFAULT '',
            times_seen INTEGER NOT NULL DEFAULT 1,
            times_prevented INTEGER NOT NULL DEFAULT 0,
            estimated_seconds_saved INTEGER NOT NULL DEFAULT 0,
            last_seen_at TEXT NOT NULL
        )
        """
    )
    existing = {row[1] for row in conn.execute("PRAGMA table_info(failure_museum)").fetchall()}
    if "keywords" not in existing:
        conn.execute("ALTER TABLE failure_museum ADD COLUMN keywords TEXT NOT NULL DEFAULT ''")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_failure_museum_cat ON failure_museum(category)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_failure_museum_seen ON failure_museum(last_seen_at DESC)")
    conn.commit()


def record_failure_event(
    *,
    signature: str,
    category: str,
    root_cause: str,
    fix_rule: str,
    keywords: str | list[str] | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Capture or increment a structured lesson in state.db failure_museum."""
    sig = re.sub(r"\s+", " ", str(signature or "").strip())[:160]
    if not sig:
        sig = "generic:" + hashlib.sha256((root_cause or "").encode("utf-8")).hexdigest()[:12]
    cat = _normalize_category(category)
    cause = str(root_cause or "Unknown failure").strip()[:500]
    rule = str(fix_rule or "Verify inputs and preconditions before retrying.").strip()[:500]
    if isinstance(keywords, list):
        kw_list = _extract_keywords(" ".join(str(k) for k in keywords) + " " + sig + " " + cause)
    else:
        kw_list = _extract_keywords(f"{keywords or ''} {sig} {cause} {rule}")
    kw_str = " ".join(kw_list)[:400]
    lid = hashlib.sha256(sig.encode("utf-8")).hexdigest()[:16]
    now = _utc_now()

    conn = open_state_db(db_path)
    try:
        ensure_failure_museum_table(conn)
        conn.execute(
            """
            INSERT INTO failure_museum (
                id, signature, category, root_cause, fix_rule, keywords,
                times_seen, times_prevented, estimated_seconds_saved, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, 1, 0, 0, ?)
            ON CONFLICT(signature) DO UPDATE SET
                category = excluded.category,
                root_cause = CASE WHEN length(excluded.root_cause) > 0 THEN excluded.root_cause ELSE failure_museum.root_cause END,
                fix_rule = CASE WHEN length(excluded.fix_rule) > 0 THEN excluded.fix_rule ELSE failure_museum.fix_rule END,
                keywords = CASE WHEN length(excluded.keywords) > length(failure_museum.keywords) THEN excluded.keywords ELSE failure_museum.keywords END,
                times_seen = failure_museum.times_seen + 1,
                last_seen_at = excluded.last_seen_at
            """,
            (lid, sig, cat, cause, rule, kw_str, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM failure_museum WHERE signature = ?", (sig,)).fetchone()
        return dict(row) if row else {
            "id": lid, "signature": sig, "category": cat, "root_cause": cause,
            "fix_rule": rule, "times_seen": 1, "times_prevented": 0, "estimated_seconds_saved": 0,
            "last_seen_at": now,
        }
    finally:
        conn.close()


def recall_lessons(
    query: str,
    *,
    categories: list[str] | set[str] | None = None,
    limit: int = 3,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Retrieve top N matching guardrails by keyword overlap, category, and severity."""
    lim = max(1, min(int(limit or 3), 10))
    q_terms = set(_extract_keywords(query))
    norm_cats = {_normalize_category(c) for c in categories} if categories else None
    conn = open_state_db(db_path)
    try:
        ensure_failure_museum_table(conn)
        rows = conn.execute("SELECT * FROM failure_museum ORDER BY times_seen DESC, last_seen_at DESC LIMIT 200").fetchall()
    finally:
        conn.close()

    scored: list[tuple[float, dict[str, Any]]] = []
    for r in rows:
        item = dict(r)
        if norm_cats and item["category"] not in norm_cats:
            continue
        item_terms = set(_extract_keywords(f"{item['signature']} {item.get('keywords', '')} {item['root_cause']} {item['fix_rule']}"))
        overlap = len(q_terms & item_terms) if q_terms else 0
        # Even when query uses different words, keep high-frequency lessons eligible at lower base score.
        freq_boost = min(5.0, float(item.get("times_seen") or 1) * 0.4)
        cat_boost = 0.5 if item["category"] in {"skeptic_catch", "circuit_trip"} else 0.2
        score = (overlap * 3.0) + freq_boost + cat_boost
        if not q_terms or overlap > 0 or len(rows) <= lim:
            scored.append((score, item))
        else:
            # Allow top universal guardrails at low score so zero-overlap fallback still works when lessons exist.
            scored.append((freq_boost * 0.2, item))

    scored.sort(key=lambda pair: (pair[0], int(pair[1].get("times_seen") or 0)), reverse=True)
    return [pair[1] for pair in scored[:lim]]


def format_guardrail_block(lessons: list[dict[str, Any]], *, max_tokens: int = 300) -> str:
    """Format top 2-3 Failure Museum lessons strictly capped at <= max_tokens (default 300 tokens)."""
    if not lessons:
        return ""
    token_budget = max(40, min(int(max_tokens or 300), 300))
    char_budget = token_budget * 4
    header = "[INDRA FAILURE MUSEUM GUARDRAILS:]"
    lines = [header]
    used_chars = len(header)
    for idx, les in enumerate(lessons[:3], 1):
        sig = str(les.get("signature") or "lesson")[:48]
        cat = str(les.get("category") or "lesson")[:20]
        seen = int(les.get("times_seen") or 1)
        rule = re.sub(r"\s+", " ", str(les.get("fix_rule") or "")).strip()[:160]
        line = f"{idx}. ({cat} {seen}x | {sig}): {rule}"
        if used_chars + 1 + len(line) > char_budget:
            rem = char_budget - used_chars - 4
            if idx == 1 and rem > 24:
                lines.append(line[:rem] + "...")
            break
        lines.append(line)
        used_chars += 1 + len(line)
    return "\n".join(lines)


def mark_lessons_prevented(
    recalled_lessons: list[dict[str, Any] | str],
    *,
    hit_signatures: set[str] | list[str] | None = None,
    run_clean: bool = True,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Increment times_prevented + estimated_seconds_saved for recalled lessons avoided cleanly."""
    if not run_clean or not recalled_lessons:
        return {"prevented_count": 0, "seconds_saved": 0, "signatures": []}
    hits = {str(s) for s in (hit_signatures or set())}
    normalized = [
        les if isinstance(les, dict) else {"signature": str(les), "category": "tool_error"}
        for les in recalled_lessons
    ]
    to_credit = [les for les in normalized if str(les.get("signature") or "") not in hits]
    if not to_credit:
        return {"prevented_count": 0, "seconds_saved": 0, "signatures": []}

    conn = open_state_db(db_path)
    total_secs = 0
    credited: list[str] = []
    try:
        ensure_failure_museum_table(conn)
        for les in to_credit:
            sig = str(les.get("signature") or "")
            if not sig:
                continue
            secs = _SECONDS_BY_CATEGORY.get(str(les.get("category") or "tool_error"), 45)
            cur = conn.execute(
                """
                UPDATE failure_museum
                SET times_prevented = times_prevented + 1,
                    estimated_seconds_saved = estimated_seconds_saved + ?
                WHERE signature = ?
                """,
                (secs, sig),
            )
            if cur.rowcount > 0:
                total_secs += secs
                credited.append(sig)
        conn.commit()
    finally:
        conn.close()
    return {"prevented_count": len(credited), "seconds_saved": total_secs, "signatures": credited}


def get_failure_museum_summary(limit: int = 50, db_path: str | Path | None = None) -> dict[str, Any]:
    """Return full Failure Museum totals and recent lessons for API/UI."""
    conn = open_state_db(db_path)
    try:
        ensure_failure_museum_table(conn)
        agg = conn.execute(
            """
            SELECT
                COUNT(*) AS total_lessons,
                COALESCE(SUM(times_seen), 0) AS total_seen,
                COALESCE(SUM(times_prevented), 0) AS total_prevented,
                COALESCE(SUM(estimated_seconds_saved), 0) AS total_seconds_saved
            FROM failure_museum
            """
        ).fetchone()
        rows = conn.execute(
            "SELECT * FROM failure_museum ORDER BY last_seen_at DESC, times_seen DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        ).fetchall()
        lessons = [dict(r) for r in rows]
        secs = int(agg["total_seconds_saved"] or 0)
        return {
            "total_lessons": int(agg["total_lessons"] or 0),
            "total_seen": int(agg["total_seen"] or 0),
            "total_prevented": int(agg["total_prevented"] or 0),
            "estimated_seconds_saved": secs,
            "estimated_hours_saved": round(secs / 3600.0, 2),
            "lessons": lessons,
        }
    finally:
        conn.close()
