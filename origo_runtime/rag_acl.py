"""Path-prefix Dual RBAC for agent and peer access in local RAG (Phase 4C + Phase 6).

Tiers (shared across Agent permissions and Org Fellow-Worker Peer permissions):
- read_allowed: full text + citations returned; runnable if code asset.
- execute_without_view: derived metadata only (citation, filename, chunk
  index, scores, char counts, text SHA-256 prefix). Raw chunk text is NEVER
  selected into the response for this tier (column projection at query time).
- execute_only: registered for tool/code execution only (entrypoints + SHA-256),
  never injected as raw source prose in RAG retrieval results.
- denied: documents excluded at SQL level (NOT IN subquery) before ranking.

Defaults:
- Agent (actor='agent'): when rules exist, unlisted paths default to
  execute_without_view (fail-closed); when NO rules exist, legacy behavior is
  read_allowed for backward compatibility.
- Org Peer (actor='peer'): ALWAYS fails closed to 'denied' unless an explicit
  matching rule grants peer_tier in {'read_allowed', 'execute_without_view',
  'execute_only'}. personal_temp/<session_id>/ is NEVER visible to peers or
  other sessions.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

TIERS = {"read_allowed", "execute_without_view", "execute_only", "denied"}
DEFAULT_TIER_WHEN_RULES_EXIST = "execute_without_view"
LEGACY_TIER_WHEN_NO_RULES = "read_allowed"
DEFAULT_PEER_TIER = "denied"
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
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='rag_acl'"
        ).fetchone()
        if row is None:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS rag_acl ("
                "path_prefix TEXT PRIMARY KEY, "
                "tier TEXT NOT NULL CHECK(tier IN ('read_allowed','execute_without_view','execute_only','denied')), "
                "peer_tier TEXT NOT NULL DEFAULT 'denied' CHECK(peer_tier IN ('read_allowed','execute_without_view','execute_only','denied')), "
                "updated_at TEXT NOT NULL DEFAULT (datetime('now')))"
            )
            return
        ddl = str(row[0] or "")
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(rag_acl)").fetchall()}
        if "execute_only" not in ddl or "peer_tier" not in cols:
            has_peer = "peer_tier" in cols
            conn.execute(
                "CREATE TABLE IF NOT EXISTS _rag_acl_migrated ("
                "path_prefix TEXT PRIMARY KEY, "
                "tier TEXT NOT NULL CHECK(tier IN ('read_allowed','execute_without_view','execute_only','denied')), "
                "peer_tier TEXT NOT NULL DEFAULT 'denied' CHECK(peer_tier IN ('read_allowed','execute_without_view','execute_only','denied')), "
                "updated_at TEXT NOT NULL DEFAULT (datetime('now')))"
            )
            if has_peer:
                conn.execute(
                    "INSERT OR REPLACE INTO _rag_acl_migrated(path_prefix, tier, peer_tier, updated_at) "
                    "SELECT path_prefix, tier, peer_tier, updated_at FROM rag_acl"
                )
            else:
                conn.execute(
                    "INSERT OR REPLACE INTO _rag_acl_migrated(path_prefix, tier, peer_tier, updated_at) "
                    "SELECT path_prefix, tier, 'denied', updated_at FROM rag_acl"
                )
            conn.execute("DROP TABLE rag_acl")
            conn.execute("ALTER TABLE _rag_acl_migrated RENAME TO rag_acl")

    def list_rules(self, conn=None) -> list[dict[str, Any]]:
        own = conn is None
        conn = conn or self._factory()
        try:
            self.ensure_table(conn)
            rows = conn.execute(
                "SELECT path_prefix, tier, COALESCE(peer_tier, 'denied') AS peer_tier FROM rag_acl ORDER BY path_prefix"
            ).fetchall()
            out = []
            for r in rows:
                try:
                    out.append({"path_prefix": r["path_prefix"], "tier": r["tier"], "peer_tier": r["peer_tier"]})
                except Exception:
                    out.append({"path_prefix": r[0], "tier": r[1], "peer_tier": r[2]})
            return out
        finally:
            if own:
                conn.close()

    def upsert_rule(
        self,
        path_prefix: str,
        tier: str,
        peer_tier: str | None = None,
        conn=None,
    ) -> dict[str, Any]:
        prefix = str(path_prefix or "").strip().replace(chr(92), "/")
        if not prefix or prefix.startswith("/") or ".." in Path(prefix).parts:
            raise ValueError("path_prefix must be a non-empty workspace-relative prefix without '..'.")
        if tier not in TIERS:
            raise ValueError(f"tier must be one of {sorted(TIERS)}.")
        if peer_tier is not None and peer_tier not in TIERS:
            raise ValueError(f"peer_tier must be one of {sorted(TIERS)}.")
        own = conn is None
        conn = conn or self._factory()
        try:
            self.ensure_table(conn)
            effective_peer = peer_tier
            if effective_peer is None:
                prev = conn.execute(
                    "SELECT COALESCE(peer_tier, 'denied') FROM rag_acl WHERE path_prefix = ?",
                    (prefix,),
                ).fetchone()
                effective_peer = str(prev[0]) if prev else DEFAULT_PEER_TIER
                if effective_peer not in TIERS:
                    effective_peer = DEFAULT_PEER_TIER
            conn.execute(
                "INSERT INTO rag_acl(path_prefix, tier, peer_tier) VALUES(?,?,?) "
                "ON CONFLICT(path_prefix) DO UPDATE SET tier=excluded.tier, peer_tier=excluded.peer_tier, updated_at=datetime('now')",
                (prefix, tier, effective_peer),
            )
            conn.commit()
            return {"path_prefix": prefix, "tier": tier, "peer_tier": effective_peer}
        finally:
            if own:
                conn.close()

    def delete_rule(self, path_prefix: str, conn=None) -> bool:
        prefix = str(path_prefix or "").strip().replace(chr(92), "/")
        if not prefix or prefix.startswith("/") or ".." in Path(prefix).parts:
            raise ValueError("path_prefix must be a non-empty workspace-relative prefix without '..'.")
        own = conn is None
        conn = conn or self._factory()
        try:
            self.ensure_table(conn)
            cur = conn.execute("DELETE FROM rag_acl WHERE path_prefix = ?", (prefix,))
            conn.commit()
            return bool(cur.rowcount)
        finally:
            if own:
                conn.close()

    def has_rules(self, conn=None) -> bool:
        return len(self.list_rules(conn)) > 0

    def tier_for(
        self,
        source_path: str,
        rules: list[dict] | None = None,
        conn=None,
        *,
        actor: str = "agent",
    ) -> str:
        rules = self.list_rules(conn) if rules is None else rules
        is_peer = str(actor or "agent").strip().lower() == "peer"
        if not rules:
            return DEFAULT_PEER_TIER if is_peer else LEGACY_TIER_WHEN_NO_RULES
        p = str(source_path or "").replace(chr(92), "/")
        default_tier = DEFAULT_PEER_TIER if is_peer else DEFAULT_TIER_WHEN_RULES_EXIST
        field = "peer_tier" if is_peer else "tier"
        best_len, best = -1, default_tier
        for r in rules:
            prefix = str(r.get("path_prefix") or "")
            if p == prefix or p.startswith(prefix.rstrip("/") + "/") or p.startswith(prefix):
                if len(prefix) > best_len:
                    best_len, best = len(prefix), str(r.get(field) or default_tier)
        return best if best in TIERS else default_tier

    def sql_visibility_partition(
        self,
        conn: sqlite3.Connection,
        session_id: str = "",
        rules: list[dict] | None = None,
        *,
        actor: str = "agent",
    ) -> tuple[set[str], set[str], list[dict]]:
        """Partition doc_ids in one SQL pass into (denied_ids, execute_without_view_ids, rules).

        Eliminates N+1 per-chunk SQL queries while ensuring denied and foreign
        personal_temp documents are excluded at SQL level before LIMIT/ranking.
        When actor == 'peer', unlisted paths fail closed to denied and
        personal_temp documents are never exposed to connected peers.
        """
        rules = self.list_rules(conn) if rules is None else rules
        is_peer = str(actor or "agent").strip().lower() == "peer"
        has_rules = len(rules) > 0
        sess = sanitize_session_id(session_id) if session_id else ""
        rows = conn.execute(
            "SELECT doc_id, "
            "COALESCE(json_extract(metadata_json, '$.source_path'), ''), "
            "COALESCE(json_extract(metadata_json, '$.source'), ''), "
            "COALESCE(json_extract(metadata_json, '$.personal_session'), ''), "
            "COALESCE(json_extract(metadata_json, '$.asset_mode'), 'rag') "
            "FROM rag_documents"
        ).fetchall()
        denied: set[str] = set()
        ewv: set[str] = set()
        for r in rows:
            try:
                doc_id = str(r[0])
                src_path = str(r[1] or r[2] or "").strip().replace(chr(92), "/")
                pers_sess = str(r[3] or "").strip()
                asset_mode = str(r[4] or "rag").strip().lower()
            except Exception:
                continue
            owner = session_of(src_path) or (pers_sess or None)
            if owner is not None:
                if is_peer or not sess or sess != owner:
                    denied.add(doc_id)
                continue
            if is_peer:
                tier = self.tier_for(src_path, rules=rules, actor="peer")
                if tier == "denied":
                    denied.add(doc_id)
                elif tier in {"execute_without_view", "execute_only"} or asset_mode == "execute_only":
                    ewv.add(doc_id)
                continue
            if has_rules:
                tier = self.tier_for(src_path, rules=rules, actor="agent")
                if tier == "denied":
                    denied.add(doc_id)
                elif tier in {"execute_without_view", "execute_only"}:
                    ewv.add(doc_id)
            elif asset_mode == "execute_only":
                ewv.add(doc_id)
        return denied, ewv, rules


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
