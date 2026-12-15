"""Multi-Indra Peer-to-Peer Federation & Org RBAC Enforcement Engine.

Allows multiple users' Indra workstations to connect via scoped invite tokens,
query shared Knowledge collections with SQL-level Org Peer RBAC fail-closed
enforcement, and inspect/run permitted execution-only assets across peers
without ever exposing private files or raw restricted secrets.

Plain ASCII punctuation only.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from .sqlite_safety import open_database

INVITE_BUNDLE_PREFIX = "indra-invite://"
PEER_TOKEN_PREFIX = "indra-peer-"
_DB_LOCK = threading.RLock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(str(raw_token or "").encode("utf-8")).hexdigest()


def _peers_db_path(home: Path | str) -> Path:
    root = Path(home).expanduser().resolve() / "workspace-data"
    root.mkdir(parents=True, exist_ok=True)
    return root / "peers.sqlite3"


@contextmanager
def _db_conn(home: Path | str):
    conn = open_database(_peers_db_path(home), prefer_wal=False, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS peer_identity (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                node_id TEXT NOT NULL,
                display_name TEXT NOT NULL,
                org_name TEXT NOT NULL,
                signing_secret TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS peer_invites (
                invite_id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                org_scope TEXT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                token_prefix TEXT NOT NULL,
                advertised_url TEXT NOT NULL DEFAULT '',
                expires_at TEXT NOT NULL,
                max_uses INTEGER NOT NULL DEFAULT 10,
                uses INTEGER NOT NULL DEFAULT 0,
                revoked INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS connected_peers (
                peer_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                org_name TEXT NOT NULL DEFAULT '',
                base_url TEXT NOT NULL,
                peer_token TEXT NOT NULL,
                remote_node_id TEXT NOT NULL DEFAULT '',
                trust_level TEXT NOT NULL DEFAULT 'org_member',
                status TEXT NOT NULL DEFAULT 'pending',
                last_ping_ms REAL NOT NULL DEFAULT 0,
                shared_docs_count INTEGER NOT NULL DEFAULT 0,
                shielded_docs_count INTEGER NOT NULL DEFAULT 0,
                last_error TEXT NOT NULL DEFAULT '',
                last_seen_at TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS peer_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                direction TEXT NOT NULL,
                peer_label TEXT NOT NULL,
                action TEXT NOT NULL,
                target TEXT NOT NULL,
                allowed_count INTEGER NOT NULL DEFAULT 0,
                shielded_denied_count INTEGER NOT NULL DEFAULT 0,
                shielded_ewv_count INTEGER NOT NULL DEFAULT 0,
                sha256_receipt TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ensure_node_identity(home: Path | str) -> dict[str, Any]:
    """Return persistent local Indra federation node identity (never exposing signing_secret)."""
    with _DB_LOCK, _db_conn(home) as conn:
        row = conn.execute("SELECT * FROM peer_identity WHERE id = 1").fetchone()
        if row is None:
            node_id = "indra-" + uuid.uuid4().hex[:12]
            host_label = socket.gethostname() or "Indra-Node"
            secret = secrets.token_hex(32)
            now = _now_iso()
            conn.execute(
                "INSERT INTO peer_identity(id, node_id, display_name, org_name, signing_secret, updated_at) VALUES(1,?,?,?,?,?)",
                (node_id, f"{host_label}", "Origo Team", secret, now),
            )
            row = conn.execute("SELECT * FROM peer_identity WHERE id = 1").fetchone()
        return {
            "node_id": str(row["node_id"]),
            "display_name": str(row["display_name"]),
            "org_name": str(row["org_name"]),
            "updated_at": str(row["updated_at"]),
        }


def update_node_identity(home: Path | str, *, display_name: str, org_name: str) -> dict[str, Any]:
    name = str(display_name or "").strip()[:80]
    org = str(org_name or "").strip()[:80]
    if not name:
        raise ValueError("display_name is required")
    ensure_node_identity(home)
    now = _now_iso()
    with _DB_LOCK, _db_conn(home) as conn:
        conn.execute(
            "UPDATE peer_identity SET display_name=?, org_name=?, updated_at=? WHERE id=1",
            (name, org or "Origo Team", now),
        )
    return ensure_node_identity(home)


def validate_peer_url(raw_url: str) -> str:
    url = str(raw_url or "").strip().rstrip("/")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Peer base_url must start with http:// or https:// and include a hostname.")
    if parsed.username or parsed.password:
        raise ValueError("Do not embed credentials inside Peer URL.")
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))


def create_invite(
    home: Path | str,
    *,
    label: str = "Org Peer",
    org_scope: str = "org_member",
    advertised_url: str = "",
    expires_hours: int = 168,
    max_uses: int = 25,
) -> dict[str, Any]:
    ident = ensure_node_identity(home)
    clean_url = validate_peer_url(advertised_url) if str(advertised_url or "").strip() else ""
    invite_id = uuid.uuid4().hex[:16]
    raw_token = f"{PEER_TOKEN_PREFIX}{secrets.token_urlsafe(24)}"
    token_hash = _hash_token(raw_token)
    now = datetime.now(timezone.utc)
    exp = (now + timedelta(hours=max(1, min(int(expires_hours or 168), 8760)))).isoformat()
    uses_cap = max(1, min(int(max_uses or 25), 500))
    clean_label = str(label or "Org Peer").strip()[:80] or "Org Peer"
    clean_scope = str(org_scope or "org_member").strip()[:40] or "org_member"
    with _DB_LOCK, _db_conn(home) as conn:
        conn.execute(
            "INSERT INTO peer_invites(invite_id, label, org_scope, token_hash, token_prefix, advertised_url, expires_at, max_uses, uses, revoked, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,0,0,?)",
            (invite_id, clean_label, clean_scope, token_hash, raw_token[:16] + "...", clean_url, exp, uses_cap, now.isoformat()),
        )
    bundle_payload = {
        "v": 1,
        "node_id": ident["node_id"],
        "name": ident["display_name"],
        "org_name": ident["org_name"],
        "url": clean_url,
        "token": raw_token,
        "scope": clean_scope,
    }
    encoded = base64.urlsafe_b64encode(json.dumps(bundle_payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    return {
        "invite_id": invite_id,
        "label": clean_label,
        "org_scope": clean_scope,
        "advertised_url": clean_url,
        "expires_at": exp,
        "max_uses": uses_cap,
        "token": raw_token,
        "invite_bundle": INVITE_BUNDLE_PREFIX + encoded,
        "node": ident,
    }


def list_invites(home: Path | str) -> list[dict[str, Any]]:
    with _DB_LOCK, _db_conn(home) as conn:
        rows = conn.execute(
            "SELECT invite_id, label, org_scope, token_prefix, advertised_url, expires_at, max_uses, uses, revoked, created_at "
            "FROM peer_invites ORDER BY created_at DESC LIMIT 50"
        ).fetchall()
    return [dict(r) for r in rows]


def revoke_invite(home: Path | str, invite_id: str) -> bool:
    with _DB_LOCK, _db_conn(home) as conn:
        cur = conn.execute("UPDATE peer_invites SET revoked=1 WHERE invite_id=?", (str(invite_id or "").strip(),))
        return bool(cur.rowcount)


def verify_inbound_peer_headers(
    home: Path | str,
    headers: Any,
    *,
    consume_use: bool = False,
) -> dict[str, Any] | None:
    """Validate inbound X-Indra-Peer-Token or Bearer token against active non-revoked invites."""
    raw_token = ""
    try:
        raw_token = str(headers.get("x-indra-peer-token") or "").strip()
        if not raw_token:
            auth = str(headers.get("authorization") or "").strip()
            if auth.lower().startswith("bearer "):
                cand = auth[7:].strip()
                if cand.startswith(PEER_TOKEN_PREFIX):
                    raw_token = cand
    except Exception:
        return None
    if not raw_token or not raw_token.startswith(PEER_TOKEN_PREFIX):
        return None
    token_hash = _hash_token(raw_token)
    now_iso = _now_iso()
    with _DB_LOCK, _db_conn(home) as conn:
        row = conn.execute(
            "SELECT invite_id, label, org_scope, token_hash, expires_at, max_uses, uses, revoked "
            "FROM peer_invites WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if row is None:
            return None
        if int(row["revoked"] or 0) != 0:
            return None
        if not hmac.compare_digest(str(row["token_hash"]), token_hash):
            return None
        if str(row["expires_at"]) <= now_iso:
            return None
        if consume_use and int(row["uses"] or 0) >= int(row["max_uses"] or 1):
            return None
        if consume_use:
            conn.execute("UPDATE peer_invites SET uses = uses + 1 WHERE invite_id=?", (row["invite_id"],))
    caller_id = ""
    try:
        caller_id = str(headers.get("x-indra-node-id") or "").strip()[:64]
    except Exception:
        caller_id = ""
    return {
        "invite_id": str(row["invite_id"]),
        "label": str(row["label"]),
        "org_scope": str(row["org_scope"]),
        "caller_node_id": caller_id or "remote-peer",
    }


def decode_invite_bundle(bundle: str) -> dict[str, Any]:
    raw = str(bundle or "").strip()
    if raw.startswith(INVITE_BUNDLE_PREFIX):
        raw_b64 = raw[len(INVITE_BUNDLE_PREFIX):].strip()
        padded = raw_b64 + "=" * (-len(raw_b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    elif raw.startswith("{"):
        data = json.loads(raw)
    else:
        raise ValueError("Invalid invite bundle format. Expected indra-invite://... or JSON object.")
    if not isinstance(data, dict) or not str(data.get("token") or "").startswith(PEER_TOKEN_PREFIX):
        raise ValueError("Invite bundle is missing a valid peer token.")
    return data


def record_peer_audit(
    home: Path | str,
    *,
    direction: str,
    peer_label: str,
    action: str,
    target: str,
    allowed_count: int = 0,
    shielded_denied_count: int = 0,
    shielded_ewv_count: int = 0,
    receipt_payload: Any = None,
) -> str:
    receipt_src = json.dumps(
        {
            "direction": direction,
            "peer_label": peer_label,
            "action": action,
            "target": target,
            "allowed_count": allowed_count,
            "shielded_denied_count": shielded_denied_count,
            "shielded_ewv_count": shielded_ewv_count,
            "payload": receipt_payload,
        },
        sort_keys=True,
        default=str,
    )
    sha_receipt = hashlib.sha256(receipt_src.encode("utf-8")).hexdigest()
    with _DB_LOCK, _db_conn(home) as conn:
        conn.execute(
            "INSERT INTO peer_audit(direction, peer_label, action, target, allowed_count, shielded_denied_count, shielded_ewv_count, sha256_receipt, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (
                str(direction)[:24],
                str(peer_label)[:100],
                str(action)[:40],
                str(target)[:240],
                int(allowed_count),
                int(shielded_denied_count),
                int(shielded_ewv_count),
                sha_receipt,
                _now_iso(),
            ),
        )
    return sha_receipt


def list_peer_audit(home: Path | str, limit: int = 40) -> list[dict[str, Any]]:
    with _DB_LOCK, _db_conn(home) as conn:
        rows = conn.execute(
            "SELECT * FROM peer_audit ORDER BY id DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        ).fetchall()
    return [dict(r) for r in rows]


def _public_peer_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    tok = str(d.pop("peer_token", "") or "")
    d["token_preview"] = (tok[:14] + "...") if tok else ""
    return d


def list_peers(home: Path | str) -> list[dict[str, Any]]:
    with _DB_LOCK, _db_conn(home) as conn:
        rows = conn.execute("SELECT * FROM connected_peers ORDER BY created_at DESC").fetchall()
    return [_public_peer_row(r) for r in rows]


def get_peer_internal(home: Path | str, peer_id: str) -> dict[str, Any] | None:
    with _DB_LOCK, _db_conn(home) as conn:
        row = conn.execute("SELECT * FROM connected_peers WHERE peer_id=?", (str(peer_id or "").strip(),)).fetchone()
    return dict(row) if row else None


def remove_peer(home: Path | str, peer_id: str) -> bool:
    with _DB_LOCK, _db_conn(home) as conn:
        cur = conn.execute("DELETE FROM connected_peers WHERE peer_id=?", (str(peer_id or "").strip(),))
        return bool(cur.rowcount)


def _rpc_post(
    peer: dict[str, Any],
    endpoint: str,
    payload: dict[str, Any],
    *,
    local_node_id: str,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 12.0,
) -> tuple[dict[str, Any], float]:
    url = str(peer["base_url"]).rstrip("/") + endpoint
    headers = {
        "X-Indra-Peer-Token": str(peer["peer_token"]),
        "X-Indra-Node-Id": str(local_node_id),
        "Content-Type": "application/json",
    }
    started = time.perf_counter()
    with httpx.Client(timeout=timeout, follow_redirects=False, transport=transport) as client:
        resp = client.post(url, headers=headers, json=payload)
    latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
    if resp.status_code == 401 or resp.status_code == 403:
        raise PermissionError(f"Peer rejected credentials (HTTP {resp.status_code})")
    if resp.status_code >= 400:
        raise ValueError(f"Peer returned HTTP {resp.status_code}: {resp.text[:200]}")
    body = resp.json()
    if not isinstance(body, dict):
        raise ValueError("Peer returned malformed JSON payload")
    return body, latency_ms


def connect_peer(
    home: Path | str,
    *,
    name: str = "",
    org_name: str = "",
    base_url: str = "",
    peer_token: str = "",
    invite_bundle: str = "",
    trust_level: str = "org_member",
    verify_handshake: bool = True,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    ident = ensure_node_identity(home)
    eff_name = str(name or "").strip()[:80]
    eff_org = str(org_name or "").strip()[:80]
    eff_url = str(base_url or "").strip()
    eff_token = str(peer_token or "").strip()
    remote_node_id = ""
    if str(invite_bundle or "").strip():
        decoded = decode_invite_bundle(invite_bundle)
        eff_token = str(decoded.get("token") or eff_token).strip()
        if not eff_url and decoded.get("url"):
            eff_url = str(decoded["url"]).strip()
        if not eff_name and decoded.get("name"):
            eff_name = str(decoded["name"]).strip()[:80]
        if not eff_org and decoded.get("org_name"):
            eff_org = str(decoded["org_name"]).strip()[:80]
        remote_node_id = str(decoded.get("node_id") or "").strip()[:64]
    clean_url = validate_peer_url(eff_url)
    if not eff_token.startswith(PEER_TOKEN_PREFIX):
        raise ValueError("Peer token must start with indra-peer-.")
    peer_id = hashlib.sha256(clean_url.encode("utf-8")).hexdigest()[:16]
    if not eff_name:
        eff_name = urllib.parse.urlsplit(clean_url).netloc or f"Peer-{peer_id[:6]}"
    status = "saved"
    latency_ms = 0.0
    shared_docs = 0
    shielded_docs = 0
    last_error = ""
    last_seen = ""
    if verify_handshake:
        try:
            pong, latency_ms = _rpc_post(
                {"base_url": clean_url, "peer_token": eff_token},
                "/api/peers/rpc/ping",
                {"caller": ident},
                local_node_id=ident["node_id"],
                transport=transport,
            )
            status = "online"
            last_seen = _now_iso()
            remote_info = pong.get("node") or {}
            remote_node_id = str(remote_info.get("node_id") or remote_node_id)
            if remote_info.get("display_name") and not str(name or "").strip():
                eff_name = str(remote_info["display_name"])[:80]
            if remote_info.get("org_name") and not str(org_name or "").strip():
                eff_org = str(remote_info["org_name"])[:80]
            stats = pong.get("acl_stats") or {}
            shared_docs = int(stats.get("peer_shared_docs") or 0)
            shielded_docs = int(stats.get("peer_denied_docs") or 0)
        except PermissionError as exc:
            raise
        except Exception as exc:
            status = "offline"
            last_error = f"{type(exc).__name__}: {str(exc)[:180]}"

    now = _now_iso()
    with _DB_LOCK, _db_conn(home) as conn:
        conn.execute(
            "INSERT INTO connected_peers(peer_id, name, org_name, base_url, peer_token, remote_node_id, trust_level, status, last_ping_ms, shared_docs_count, shielded_docs_count, last_error, last_seen_at, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(peer_id) DO UPDATE SET name=excluded.name, org_name=excluded.org_name, base_url=excluded.base_url, "
            "peer_token=excluded.peer_token, remote_node_id=excluded.remote_node_id, trust_level=excluded.trust_level, "
            "status=excluded.status, last_ping_ms=excluded.last_ping_ms, shared_docs_count=excluded.shared_docs_count, "
            "shielded_docs_count=excluded.shielded_docs_count, last_error=excluded.last_error, last_seen_at=excluded.last_seen_at",
            (
                peer_id,
                eff_name,
                eff_org or "Org Peer",
                clean_url,
                eff_token,
                remote_node_id,
                str(trust_level or "org_member")[:40],
                status,
                latency_ms,
                shared_docs,
                shielded_docs,
                last_error,
                last_seen,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM connected_peers WHERE peer_id=?", (peer_id,)).fetchone()
    record_peer_audit(
        home,
        direction="outbound",
        peer_label=eff_name,
        action="peer.connected",
        target=clean_url,
        allowed_count=shared_docs,
        shielded_denied_count=shielded_docs,
        receipt_payload={"status": status, "remote_node_id": remote_node_id},
    )
    return _public_peer_row(row)


def ping_peer(home: Path | str, peer_id: str, *, transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    peer = get_peer_internal(home, peer_id)
    if not peer:
        raise FileNotFoundError("Connected peer not found")
    ident = ensure_node_identity(home)
    try:
        pong, latency_ms = _rpc_post(
            peer,
            "/api/peers/rpc/ping",
            {"caller": ident},
            local_node_id=ident["node_id"],
            transport=transport,
        )
        stats = pong.get("acl_stats") or {}
        shared_docs = int(stats.get("peer_shared_docs") or 0)
        shielded_docs = int(stats.get("peer_denied_docs") or 0)
        status = "online"
        last_seen = _now_iso()
        err = ""
    except PermissionError as exc:
        status = "unauthorized"
        latency_ms = 0.0
        shared_docs = int(peer.get("shared_docs_count") or 0)
        shielded_docs = int(peer.get("shielded_docs_count") or 0)
        last_seen = peer.get("last_seen_at") or ""
        err = str(exc)[:200]
    except Exception as exc:
        status = "offline"
        latency_ms = 0.0
        shared_docs = int(peer.get("shared_docs_count") or 0)
        shielded_docs = int(peer.get("shielded_docs_count") or 0)
        last_seen = peer.get("last_seen_at") or ""
        err = f"{type(exc).__name__}: {str(exc)[:180]}"

    with _DB_LOCK, _db_conn(home) as conn:
        conn.execute(
            "UPDATE connected_peers SET status=?, last_ping_ms=?, shared_docs_count=?, shielded_docs_count=?, last_error=?, last_seen_at=? WHERE peer_id=?",
            (status, latency_ms, shared_docs, shielded_docs, err, last_seen, peer_id),
        )
        row = conn.execute("SELECT * FROM connected_peers WHERE peer_id=?", (peer_id,)).fetchone()
    return _public_peer_row(row)


def query_peer(
    home: Path | str,
    peer_id: str,
    *,
    query: str,
    project: str = "library",
    limit: int = 6,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    peer = get_peer_internal(home, peer_id)
    if not peer:
        raise FileNotFoundError("Connected peer not found")
    ident = ensure_node_identity(home)
    body, latency_ms = _rpc_post(
        peer,
        "/api/peers/rpc/query",
        {"query": query, "project": project, "limit": max(1, min(int(limit), 12))},
        local_node_id=ident["node_id"],
        transport=transport,
    )
    hits = body.get("results") or []
    denied_c = int(body.get("shielded_denied_count") or 0)
    ewv_c = int(body.get("shielded_ewv_count") or 0)
    receipt = record_peer_audit(
        home,
        direction="outbound",
        peer_label=peer["name"],
        action="peer.query",
        target=query[:180],
        allowed_count=len(hits),
        shielded_denied_count=denied_c,
        shielded_ewv_count=ewv_c,
        receipt_payload=body.get("sha256_receipt"),
    )
    return {
        "peer": _public_peer_row(peer),
        "latency_ms": latency_ms,
        "local_audit_receipt": receipt,
        **body,
    }


def list_peer_executables(
    home: Path | str,
    peer_id: str,
    *,
    project: str = "library",
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    peer = get_peer_internal(home, peer_id)
    if not peer:
        raise FileNotFoundError("Connected peer not found")
    ident = ensure_node_identity(home)
    body, latency_ms = _rpc_post(
        peer,
        "/api/peers/rpc/executables",
        {"project": project},
        local_node_id=ident["node_id"],
        transport=transport,
    )
    return {"peer": _public_peer_row(peer), "latency_ms": latency_ms, **body}


def execute_on_peer(
    home: Path | str,
    peer_id: str,
    *,
    doc_id: str,
    mode: str = "inspect",
    entrypoint: str = "",
    args_json: dict[str, Any] | None = None,
    project: str = "library",
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    peer = get_peer_internal(home, peer_id)
    if not peer:
        raise FileNotFoundError("Connected peer not found")
    ident = ensure_node_identity(home)
    body, latency_ms = _rpc_post(
        peer,
        "/api/peers/rpc/execute",
        {
            "doc_id": doc_id,
            "mode": mode,
            "entrypoint": entrypoint,
            "args_json": args_json or {},
            "project": project,
        },
        local_node_id=ident["node_id"],
        transport=transport,
        timeout=25.0,
    )
    receipt = record_peer_audit(
        home,
        direction="outbound",
        peer_label=peer["name"],
        action=f"peer.execute.{mode}",
        target=f"{doc_id}:{entrypoint}"[:180],
        allowed_count=1 if body.get("ok") else 0,
        shielded_denied_count=0,
        shielded_ewv_count=1 if body.get("ewv_protected") else 0,
        receipt_payload=body.get("sha256_receipt"),
    )
    return {"peer": _public_peer_row(peer), "latency_ms": latency_ms, "local_audit_receipt": receipt, **body}


def _sanitize_ewv_stderr(raw_stderr: str) -> str:
    """Strip file paths and source-code lines from stderr for EWV/execute_only assets."""
    lines = [ln.strip() for ln in str(raw_stderr or "").splitlines() if ln.strip()]
    if not lines:
        return "Execution failed (traceback hidden by execute_without_view policy)."
    tail = lines[-1]
    if tail.lower().startswith("file ") or ":" not in tail:
        return "Execution failed (traceback hidden by execute_without_view policy)."
    exc_type = tail.split(":", 1)[0].strip()[:60]
    return f"Execution failed ({exc_type}; source traceback redacted under Org RBAC policy)."


def inspect_or_execute_local_asset(
    ws: Any,
    *,
    doc_id: str,
    project: str = "library",
    mode: str = "inspect",
    entrypoint: str = "",
    args_json: dict[str, Any] | None = None,
    actor: str = "peer",
) -> dict[str, Any]:
    """Enforce Org RBAC on local executable asset before returning AST summary or executing dry-run."""
    if mode not in {"inspect", "run_entrypoint"}:
        raise ValueError("Unsupported peer asset mode; expected 'inspect' or 'run_entrypoint'.")
    if mode == "run_entrypoint" and project == "library":
        raise PermissionError("Remote execution requires a granted project collection matching the verified RBAC source path.")
    engine = ws.engine(project)
    with engine._connection() as conn:
        if engine._acl is not None:
            denied_ids, ewv_ids, rules = engine._acl.sql_visibility_partition(conn, actor=actor)
        else:
            denied_ids, ewv_ids, rules = set(), set(), []
        if doc_id in denied_ids:
            raise PermissionError("Access denied by Org RBAC policy for this asset.")
        row = conn.execute(
            "SELECT doc_id, filename, content_hash, metadata_json FROM rag_documents WHERE doc_id=?",
            (doc_id,),
        ).fetchone()
    if row is None:
        raise FileNotFoundError("Asset not found in this collection.")
    meta = json.loads(row["metadata_json"] or "{}")
    src_path = str(meta.get("source_path") or meta.get("source") or row["filename"] or "").replace("\\", "/")
    if engine._acl is not None:
        tier = engine._acl.tier_for(src_path, rules=rules, actor=actor)
    else:
        tier = "denied" if actor == "peer" else "read_allowed"
    if tier == "denied":
        raise PermissionError("Access denied by Org RBAC policy for this path prefix.")
    is_ewv = tier in {"execute_without_view", "execute_only"} or doc_id in ewv_ids
    entrypoints = meta.get("entrypoints") or []
    result: dict[str, Any] = {
        "ok": True,
        "doc_id": row["doc_id"],
        "filename": row["filename"],
        "source_path": src_path,
        "acl_tier": tier,
        "ewv_protected": is_ewv,
        "asset_mode": meta.get("asset_mode", "execute_only"),
        "language": meta.get("language", "python"),
        "entrypoints": entrypoints,
        "content_sha256_16": str(row["content_hash"])[:16],
        "mode": mode,
        "source_excerpt": "",
    }
    if not is_ewv and tier == "read_allowed":
        with engine._connection() as conn:
            ch = conn.execute("SELECT text FROM rag_chunks WHERE doc_id=? ORDER BY chunk_index LIMIT 1", (doc_id,)).fetchone()
            if ch:
                result["source_excerpt"] = str(ch["text"])[:1500]
    if mode == "run_entrypoint":
        # Execute only inside an explicitly granted project folder where the path is verified and hash matches.
        proj_files = {str(f["relative"]).replace("\\", "/"): Path(f["path"]) for f in ws.files(project)}
        disk_path = proj_files.get(src_path)
        if not disk_path or not disk_path.is_file() or disk_path.suffix.lower() != ".py":
            raise PermissionError("Remote execution requires a granted Python script matching the verified RBAC source path.")
        disk_hash = hashlib.sha256(disk_path.read_bytes()).hexdigest()
        if disk_hash != str(row["content_hash"]):
            raise PermissionError("Disk file SHA-256 changed since RBAC indexing; re-index before execution.")
        ep_names = {str(e.get("name") or "") for e in entrypoints}
        target_fn = str(entrypoint or "").strip()
        if target_fn and target_fn not in ep_names:
            raise ValueError(f"Entrypoint {target_fn!r} is not declared in verified AST entrypoints.")
        runner = (
            "import importlib.util, json, sys; "
            "p = sys.argv[1]; fn = sys.argv[2]; args = json.loads(sys.argv[3]); "
            "spec = importlib.util.spec_from_file_location('indra_peer_asset', p); "
            "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
            "res = getattr(mod, fn)(**args) if (fn and isinstance(args, dict)) else (getattr(mod, fn)() if fn else {'loaded': True}); "
            "print(json.dumps({'result': res}, default=str))"
        )
        safe_env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(
            [sys.executable, "-I", "-c", runner, str(disk_path), target_fn, json.dumps(args_json or {})],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
            env=safe_env,
            creationflags=flags,
        )
        result["exit_code"] = proc.returncode
        result["stdout"] = (proc.stdout or "")[:2000]
        if proc.returncode != 0:
            result["stderr"] = _sanitize_ewv_stderr(proc.stderr or "") if is_ewv else (proc.stderr or "")[:500]
        else:
            result["stderr"] = ""
        result["ok"] = proc.returncode == 0
    receipt_body = json.dumps(
        {
            "doc_id": result["doc_id"],
            "tier": tier,
            "mode": mode,
            "hash": result["content_sha256_16"],
            "exit_code": result.get("exit_code", 0),
        },
        sort_keys=True,
    )
    result["sha256_receipt"] = hashlib.sha256(receipt_body.encode("utf-8")).hexdigest()
    return result
