"""Path-prefix RBAC for the local RAG index (Phase 4C).

Tiers:
- read_allowed: full text + citations returned.
- execute_without_view: derived metadata only (citation, filename, chunk
  index, scores, char counts, text SHA-256 prefix). Raw chunk text is NEVER
  selected into the response for this tier (column projection at query time).
- denied: documents excluded at SQL level (NOT IN subquery) before ranking.

Default when rules exist: unlisted paths -> execute_without_view (fail-closed).
When NO rules exist: legacy behavior (everything read_allowed) for backward
compatibility. personal_temp/<session_id>/ docs are session-scoped and are
only visible to that session regardless of tier.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

TIERS = {"read_allowed", "execute_without_view", "denied"}
DEFAULT_TIER_WHEN_RULES_EXIST = "execute_without_view"
LEGACY_TIER_WHEN_NO_RULES = "read_allowed"
_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def sanitize_session_id(session_id: str) -> str:
    """Reject traversal / separators. Raises ValueError on anything unsafe."""
    s = str(session_id or "")
    if not _SESSION_RE.fullmatch(s):
    # regex already excludes dots/slashes/backslashes
        raise ValueError("Invalid session_id: must be 1-64 chars of [A-Za-z0-9_-] (no separators or dots).")
    return s


def personal_temp_relpath(session_id: str, filename: str) -> str:
    sid = sanitize_session_id(session_id)
    name = Path(str(filename or "")).name
    if not name or name in {".", ".."}:
        raise ValueError("Invalid personal_temp filename.")
    return f"personal_temp/{sid}/{name}"


class RACL:
    """ACL table living beside rag.sqlite3 (same DB file, own table)."""

    def __init__(self, conn_factory):
        self._factory = conn_factory  # () -> sqlite3.Connection (caller manages)

    def ensure_table(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS rag_acl ("
            "path_prefix TEXT PRIMARY KEY, tier TEXT NOT NULL "
            "CHECK(tier IN ('read_allowed','execute_without_view','denied')), "
            "updated_at TEXT NOT NULL DEFAULT (datetime('now')))"
        )

    def list_rules(self, conn=None) -> list[dict[str, Any]]:
        own = conn is None
        conn = conn or self._factory()
        try:
            self.ensure_table(conn)
            rows = conn.execute("SELECT path_prefix, tier FROM rag_acl ORDER BY path_prefix").fetchall()
            keys = rows[0].keys() if rows else []
            out = []
            for r in rows:
                try: out.append({"path_prefix": r["path_prefix"], "tier": r["tier"]})
                except Exception: out.append({"path_prefix": r[0], "tier": r[1]})
            return out
        finally:
            if own: conn.close()

    def upsert_rule(self, path_prefix: str, tier: str, conn=None) -> dict[str, Any]:
        prefix = str(path_prefix or "").strip().replace(chr(92), "/")
        if not prefix or prefix.startswith("/") or ".." in Path(prefix).parts:
            raise ValueError("path_prefix must be a non-empty workspace-relative prefix without '..'.")
        if tier not in TIERS:
            raise ValueError(f"tier must be one of {sorted(TIERS)}.")
        own = conn is None
        conn = conn or self._factory()
        try:
            self.ensure_table(conn)
            conn.execute(
                "INSERT INTO rag_acl(path_prefix, tier) VALUES(?,?) "
                "ON CONFLICT(path_prefix) DO UPDATE SET tier=excluded.tier, updated_at=datetime('now')",
                (prefix, tier),
            )
            conn.commit()
            return {"path_prefix": prefix, "tier": tier}
        finally:
            if own: conn.close()

    def has_rules(self, conn=None) -> bool:
        return len(self.list_rules(conn)) > 0

    def tier_for(self, source_path: str, rules: list[dict] | None = None, conn=None) -> str:
        rules = self.list_rules(conn) if rules is None else rules
        if not rules:
            return LEGACY_TIER_WHEN_NO_RULES
        p = str(source_path or "").replace(chr(92), "/")
        best_len, best = -1, DEFAULT_TIER_WHEN_RULES_EXIST
        for r in rules:
            prefix = str(r.get("path_prefix") or "")
            if p == prefix or p.startswith(prefix.rstrip("/") + "/") or p.startswith(prefix):
                if len(prefix) > best_len:
                    best_len, best = len(prefix), str(r.get("tier") or DEFAULT_TIER_WHEN_RULES_EXIST)
        return best if best in TIERS else DEFAULT_TIER_WHEN_RULES_EXIST


def doc_source_path(metadata_json: str | None) -> str:
    """Extract the org path for ACL matching from rag_documents.metadata_json."""
    import json as _json
    try:
        meta = _json.loads(metadata_json or "{}")
    except Exception:
        return ""
    for key in ("source_path", "path", "source"):
        v = str(meta.get(key) or "").strip()
        if v:
            return v.replace(chr(92), "/")
    return ""


def session_of(source_path: str) -> str | None:
    """Return <session_id> iff path is personal_temp/<session_id>/..., else None."""
    p = str(source_path or "").replace(chr(92), "/")
    m = re.match(r"^personal_temp/([^/]+)/", p)
    return m.group(1) if m else None
