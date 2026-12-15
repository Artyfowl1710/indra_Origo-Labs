"""Multi-Indra Peer-to-Peer Federation and Org RBAC Collaboration routes."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from hermes_cli.config import get_hermes_home
from hermes_cli.origo_workspace import workspace as _workspace
from hermes_cli.web_deps import late

router = APIRouter(tags=["peers"])
require_token = late("_require_token")


def _peer_ctx(request: Request):
    from hermes_cli.web_server_profiles import _profile_scope

    profile = request.query_params.get("profile")
    with _profile_scope(profile):
        home = Path(get_hermes_home())
        ws = _workspace()
        return home, ws


def _require_peer_rpc(request: Request) -> tuple[Path, Any, dict[str, Any]]:
    from origo_runtime.peers import verify_inbound_peer_headers

    home, ws = _peer_ctx(request)
    principal = getattr(request.state, "peer_principal", None)
    if principal is None:
        consume = request.url.path.endswith("/ping")
        principal = verify_inbound_peer_headers(home, request.headers, consume_use=consume)
    if principal is None:
        raise HTTPException(status_code=401, detail="Invalid, expired, or revoked Indra peer invite token.")
    return home, ws, principal


class PeerIdentityReq(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)
    org_name: str = Field(default="Origo Team", max_length=80)


class PeerInviteReq(BaseModel):
    label: str = Field(default="Org Teammate", max_length=80)
    org_scope: str = Field(default="org_member", max_length=40)
    advertised_url: str = Field(default="", max_length=320)
    expires_hours: int = Field(default=168, ge=1, le=8760)
    max_uses: int = Field(default=25, ge=1, le=500)


class PeerConnectReq(BaseModel):
    name: str = Field(default="", max_length=80)
    org_name: str = Field(default="", max_length=80)
    base_url: str = Field(default="", max_length=320)
    peer_token: str = Field(default="", max_length=256)
    invite_bundle: str = Field(default="", max_length=4096)
    trust_level: str = Field(default="org_member", max_length=40)
    verify_handshake: bool = True


class PeerQueryReq(BaseModel):
    query: str = Field(min_length=1, max_length=1200)
    project: str = Field(default="library", max_length=64)
    limit: int = Field(default=6, ge=1, le=12)


class PeerExecuteReq(BaseModel):
    doc_id: str = Field(min_length=8, max_length=64)
    mode: str = Field(default="inspect", max_length=40)
    entrypoint: str = Field(default="", max_length=120)
    args_json: dict[str, Any] = Field(default_factory=dict)
    project: str = Field(default="library", max_length=64)


class PeerRpcQueryReq(BaseModel):
    query: str = Field(min_length=1, max_length=1200)
    project: str = Field(default="library", max_length=64)
    limit: int = Field(default=6, ge=1, le=12)


class PeerRpcExecListReq(BaseModel):
    project: str = Field(default="library", max_length=64)


# ---------------------------------------------------------------------------
# Owner UI Endpoints (Protected by local session token)
# ---------------------------------------------------------------------------


@router.get("/api/peers")
def peers_overview(request: Request, project: str = "library"):
    require_token(request)
    from origo_runtime.peers import (
        ensure_node_identity,
        list_invites,
        list_peer_audit,
        list_peers,
    )

    home, ws = _peer_ctx(request)
    engine = ws.engine(project)
    return {
        "node": ensure_node_identity(home),
        "peers": list_peers(home),
        "invites": list_invites(home),
        "audit": list_peer_audit(home, limit=30),
        "acl_stats": engine.acl_stats() if hasattr(engine, "acl_stats") else {},
        "acl_rules": engine.acl_rules() if hasattr(engine, "acl_rules") else [],
    }


@router.put("/api/peers/identity")
def peers_update_identity(body: PeerIdentityReq, request: Request):
    require_token(request)
    from origo_runtime.peers import update_node_identity

    home, _ws = _peer_ctx(request)
    try:
        node = update_node_identity(home, display_name=body.display_name, org_name=body.org_name)
        return {"ok": True, "node": node}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/peers/invite")
def peers_create_invite(body: PeerInviteReq, request: Request):
    require_token(request)
    from origo_runtime.peers import create_invite

    home, ws = _peer_ctx(request)
    adv_url = body.advertised_url.strip()
    if not adv_url:
        host_hdr = str(request.headers.get("host") or "").strip()
        scheme = request.url.scheme or "http"
        if host_hdr:
            adv_url = f"{scheme}://{host_hdr}"
    try:
        invite = create_invite(
            home,
            label=body.label,
            org_scope=body.org_scope,
            advertised_url=adv_url,
            expires_hours=body.expires_hours,
            max_uses=body.max_uses,
        )
        ws.audit.append("peer.invite_created", {"invite_id": invite["invite_id"], "label": body.label})
        return invite
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/api/peers/invite/{invite_id}")
def peers_revoke_invite(invite_id: str, request: Request):
    require_token(request)
    from origo_runtime.peers import revoke_invite

    home, ws = _peer_ctx(request)
    ok = revoke_invite(home, invite_id)
    ws.audit.append("peer.invite_revoked", {"invite_id": invite_id, "revoked": ok})
    return {"revoked": ok}


# ---------------------------------------------------------------------------
# Inbound Peer-to-Peer RPC Endpoints (Literal paths MUST precede /{peer_id}!)
# ---------------------------------------------------------------------------


@router.post("/api/peers/rpc/ping")
def peer_rpc_ping(request: Request):
    from origo_runtime.peers import ensure_node_identity, record_peer_audit

    home, ws, principal = _require_peer_rpc(request)
    engine = ws.engine("library")
    stats = engine.acl_stats() if hasattr(engine, "acl_stats") else {}
    ident = ensure_node_identity(home)
    record_peer_audit(
        home,
        direction="inbound",
        peer_label=principal.get("label") or principal.get("caller_node_id") or "peer",
        action="rpc.ping",
        target="library",
        allowed_count=int(stats.get("peer_shared_docs") or 0),
        shielded_denied_count=int(stats.get("peer_denied_docs") or 0),
        shielded_ewv_count=int(stats.get("peer_ewv_docs") or 0),
        receipt_payload=ident,
    )
    return {"ok": True, "node": ident, "acl_stats": stats, "scope": principal.get("org_scope")}


@router.post("/api/peers/rpc/query")
def peer_rpc_query(body: PeerRpcQueryReq, request: Request):
    from origo_runtime.peers import ensure_node_identity, record_peer_audit

    home, ws, principal = _require_peer_rpc(request)
    try:
        engine = ws.engine(body.project)
        res = engine.search(body.query, limit=body.limit, include_context=True, actor="peer")
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    # Fail-closed double filter over serialized hits: ensure no denied hits or EWV text leave this node.
    safe_hits = []
    for row in res.get("results") or []:
        tier = str(row.get("acl_tier") or "denied")
        if tier == "denied":
            continue
        item = dict(row)
        if tier in {"execute_without_view", "execute_only"}:
            item["text"] = ""
        safe_hits.append(item)

    ident = ensure_node_identity(home)
    denied_count = int(res.get("shielded_denied_count") or 0)
    ewv_count = int(res.get("shielded_ewv_count") or 0)
    sha_receipt = record_peer_audit(
        home,
        direction="inbound",
        peer_label=principal.get("label") or principal.get("caller_node_id") or "peer",
        action="rpc.query",
        target=body.query[:160],
        allowed_count=len(safe_hits),
        shielded_denied_count=denied_count,
        shielded_ewv_count=ewv_count,
        receipt_payload=[r.get("text_sha256_16") for r in safe_hits],
    )
    ws.audit.append(
        "peer.query_served",
        {
            "caller": principal.get("label"),
            "allowed_hits": len(safe_hits),
            "shielded_denied": denied_count,
            "sha256_receipt": sha_receipt,
        },
    )
    return {
        "node": ident,
        "query": body.query,
        "count": len(safe_hits),
        "results": safe_hits,
        "retrieval_mode": res.get("retrieval_mode"),
        "quantization": res.get("quantization"),
        "latency_ms": res.get("latency_ms"),
        "shielded_denied_count": denied_count,
        "shielded_ewv_count": ewv_count,
        "sha256_receipt": sha_receipt,
        "enforcement": "fail-closed Org Peer RBAC enforced at SQL level",
    }


@router.post("/api/peers/rpc/executables")
def peer_rpc_executables(body: PeerRpcExecListReq, request: Request):
    from origo_runtime.peers import ensure_node_identity, record_peer_audit

    home, ws, principal = _require_peer_rpc(request)
    try:
        engine = ws.engine(body.project)
        items = engine.list_executable_assets(actor="peer")
        return {"node": ensure_node_identity(home), "executables": items}
    except PermissionError as exc:
        record_peer_audit(
            home,
            direction="inbound",
            peer_label=principal.get("label") or principal.get("caller_node_id") or "peer",
            action="rpc.executables.denied",
            target=body.project,
            shielded_denied_count=1,
            receipt_payload=str(exc),
        )
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/peers/rpc/execute")
def peer_rpc_execute(body: PeerExecuteReq, request: Request):
    from origo_runtime.peers import ensure_node_identity, inspect_or_execute_local_asset, record_peer_audit

    home, ws, principal = _require_peer_rpc(request)
    peer_label = principal.get("label") or principal.get("caller_node_id") or "peer"
    org_scope = str(principal.get("org_scope") or "").strip().lower()
    if body.mode == "run_entrypoint" and org_scope in {"read_only", "query_only"}:
        record_peer_audit(
            home,
            direction="inbound",
            peer_label=peer_label,
            action="rpc.execute.denied_scope",
            target=body.doc_id,
            shielded_denied_count=1,
            receipt_payload=org_scope,
        )
        ws.audit.append("peer.execute_denied", {"doc_id": body.doc_id, "reason": "read_only_scope"})
        raise HTTPException(403, "Invite org_scope does not permit remote code execution.")
    try:
        res = inspect_or_execute_local_asset(
            ws,
            doc_id=body.doc_id,
            project=body.project,
            mode=body.mode,
            entrypoint=body.entrypoint,
            args_json=body.args_json,
            actor="peer",
        )
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        record_peer_audit(
            home,
            direction="inbound",
            peer_label=peer_label,
            action=f"rpc.execute.{body.mode}.denied",
            target=body.doc_id,
            shielded_denied_count=1,
            receipt_payload=str(exc),
        )
        ws.audit.append("peer.execute_denied", {"doc_id": body.doc_id, "reason": "org_rbac_denied"})
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    record_peer_audit(
        home,
        direction="inbound",
        peer_label=peer_label,
        action=f"rpc.execute.{body.mode}",
        target=body.doc_id,
        allowed_count=1 if res.get("ok") else 0,
        shielded_denied_count=0,
        shielded_ewv_count=1 if res.get("ewv_protected") else 0,
        receipt_payload=res.get("sha256_receipt"),
    )
    ws.audit.append("peer.asset_accessed", {"doc_id": body.doc_id, "mode": body.mode, "tier": res.get("acl_tier")})
    return {"node": ensure_node_identity(home), **res}


@router.post("/api/peers/connect")
def peers_connect(body: PeerConnectReq, request: Request):
    require_token(request)
    from origo_runtime.peers import connect_peer

    home, ws = _peer_ctx(request)
    try:
        peer = connect_peer(
            home,
            name=body.name,
            org_name=body.org_name,
            base_url=body.base_url,
            peer_token=body.peer_token,
            invite_bundle=body.invite_bundle,
            trust_level=body.trust_level,
            verify_handshake=body.verify_handshake,
        )
        ws.audit.append("peer.connected", {"peer_id": peer["peer_id"], "status": peer["status"]})
        return {"ok": True, "peer": peer}
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/peers/{peer_id}/ping")
def peers_ping(peer_id: str, request: Request):
    require_token(request)
    from origo_runtime.peers import ping_peer

    home, _ws = _peer_ctx(request)
    try:
        peer = ping_peer(home, peer_id)
        return {"ok": peer.get("status") == "online", "peer": peer}
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.delete("/api/peers/{peer_id}")
def peers_remove(peer_id: str, request: Request):
    require_token(request)
    from origo_runtime.peers import remove_peer

    home, ws = _peer_ctx(request)
    removed = remove_peer(home, peer_id)
    ws.audit.append("peer.removed", {"peer_id": peer_id, "removed": removed})
    return {"removed": removed}


@router.post("/api/peers/{peer_id}/query")
def peers_query(peer_id: str, body: PeerQueryReq, request: Request):
    require_token(request)
    from origo_runtime.peers import query_peer

    home, ws = _peer_ctx(request)
    try:
        res = query_peer(home, peer_id, query=body.query, project=body.project, limit=body.limit)
        ws.audit.append("peer.federated_query", {"peer_id": peer_id, "count": res.get("count", 0)})
        return res
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/api/peers/{peer_id}/executables")
def peers_executables(peer_id: str, request: Request, project: str = "library"):
    require_token(request)
    from origo_runtime.peers import list_peer_executables

    home, _ws = _peer_ctx(request)
    try:
        return list_peer_executables(home, peer_id, project=project)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/peers/{peer_id}/execute")
def peers_execute(peer_id: str, body: PeerExecuteReq, request: Request):
    require_token(request)
    from origo_runtime.peers import execute_on_peer

    home, _ws = _peer_ctx(request)
    try:
        return execute_on_peer(
            home,
            peer_id,
            doc_id=body.doc_id,
            mode=body.mode,
            entrypoint=body.entrypoint,
            args_json=body.args_json,
            project=body.project,
        )
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

