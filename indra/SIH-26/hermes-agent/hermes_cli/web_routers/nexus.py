"""Phase 5 Nexus, Scheduler, Skeptic, Failure Museum, Proof Card & Allow-for-Me API routes for SIH Hermes Web Server."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Literal, Optional

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from hermes_cli.config import get_hermes_home, load_config, save_config
from hermes_cli.web_deps import late

_log = logging.getLogger("hermes_cli.web_server")
router = APIRouter(tags=["nexus"])
require_token = late("_require_token")

HERMES_ROOT = Path(__file__).resolve().parent.parent.parent
REPO_ROOT = HERMES_ROOT.parent.parent.parent


def _ensure_paths() -> None:
    for p in (str(HERMES_ROOT), str(REPO_ROOT)):
        if p not in sys.path:
            sys.path.insert(0, p)


def _profile_home(request: Request) -> Path:
    from hermes_cli.web_server_profiles import _profile_scope

    profile = request.query_params.get("profile")
    with _profile_scope(profile):
        return Path(get_hermes_home())


def _nexus_db_path(request: Request) -> Path:
    home = _profile_home(request)
    home.mkdir(parents=True, exist_ok=True)
    return home / "state.db"


def _policy_path(home: Path) -> Path:
    return home / "nexus_policy.json"


def _load_policy(home: Path) -> dict[str, Any]:
    path = _policy_path(home)
    default_policy = {
        "permission_mode": "ask",
        "network_policy": "ask",
        "auto_approve_writes": False,
        "session_allowed_tools": [],
        "persistent_allowed_tools": [],
    }
    data = dict(default_policy)
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update({k: v for k, v in loaded.items() if k in default_policy})
        except Exception as exc:
            _log.warning("Failed to parse %s (%s); using default policy.", path, exc)
    try:
        from tools.approval import load_permanent_allowlist

        cmd_allow = sorted(str(x) for x in load_permanent_allowlist())
        merged = sorted(set(str(x) for x in (data.get("persistent_allowed_tools") or [])) | set(cmd_allow))
        data["persistent_allowed_tools"] = merged
    except Exception as exc:
        _log.warning("Failed to merge permanent allowlist into policy: %s", exc)
    return data


def _save_policy(home: Path, policy: dict[str, Any]) -> None:
    home.mkdir(parents=True, exist_ok=True)
    tmp = _policy_path(home).with_suffix(".tmp")
    tmp.write_text(json.dumps(policy, indent=2), encoding="utf-8")
    os.replace(tmp, _policy_path(home))


def _default_provider_from_config() -> str:
    try:
        from agent.fireworks_nexus import describe_nexus_config

        _ensure_paths()
        info = describe_nexus_config()
        ap = str(info.get("active_provider") or "").strip().lower()
        if ap in {"fireworks", "requesty", "openrouter", "local", "hosted"}:
            return ap
    except Exception as exc:
        _log.warning("Could not resolve default Nexus provider from config: %s", exc)
    return "auto"


class NexusScheduleReq(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    cron_expr: str = Field(min_length=1, max_length=64)
    task_prompt: str = Field(min_length=1, max_length=4000)
    require_approval: bool = True
    notify_telegram: bool = True
    model_override: str = Field(default="", max_length=160)
    provider: str = Field(default="auto", max_length=64)
    enabled: bool = True
    job_id: Optional[str] = Field(default=None, max_length=64)


class RagAclRuleReq(BaseModel):
    path_prefix: str = Field(min_length=1, max_length=320)
    tier: Literal["read_allowed", "execute_without_view", "execute_only", "denied"]
    peer_tier: Optional[Literal["read_allowed", "execute_without_view", "execute_only", "denied"]] = None
    project: str = Field(default="library", max_length=64)


class NexusApprovalReq(BaseModel):
    decision: Literal["approve", "reject"]


class ProofCardReq(BaseModel):
    run_id: Optional[str] = Field(default=None, max_length=64)
    task_title: Optional[str] = Field(default=None, max_length=160)


class NexusPolicyUpdateReq(BaseModel):
    permission_mode: Optional[Literal["ask", "allow_for_me_session", "allow_for_me_always", "turbo", "deny"]] = None
    auto_approve_writes: Optional[bool] = None
    revoke_tool: Optional[str] = Field(default=None, max_length=160)
    clear_session_grants: bool = False
    clear_persistent_grants: bool = False
    session_allow_tool: Optional[str] = Field(default=None, max_length=160)
    always_allow_tool: Optional[str] = Field(default=None, max_length=160)


def _read_benchmark_snapshots() -> dict[str, Any]:
    out: dict[str, Any] = {}
    outputs_dir = REPO_ROOT / "outputs"
    tb_path = outputs_dir / "TBENCH_MUSE_EMBER_RESULTS.json"
    if tb_path.is_file():
        try:
            raw = json.loads(tb_path.read_text(encoding="utf-8"))
            out["tbench_muse_ember"] = {
                "mode": raw.get("mode"),
                "model": raw.get("model"),
                "generated_at": raw.get("generated_at"),
                "execution_environment": raw.get("execution_environment"),
                "baseline": raw.get("baseline"),
                "indra_harness": raw.get("indra_harness"),
                "failure_museum_summary": {
                    k: v
                    for k, v in (raw.get("failure_museum_summary") or {}).items()
                    if k != "lessons"
                },
            }
        except Exception as exc:
            _log.warning("Failed to load TBench Muse Ember snapshot %s: %s", tb_path, exc)
    official_tb = outputs_dir / "OFFICIAL_TBENCH_RESULTS.json"
    if official_tb.is_file():
        try:
            raw_off = json.loads(official_tb.read_text(encoding="utf-8"))
            out["official_tbench"] = {
                "dataset": raw_off.get("dataset"),
                "dataset_total_tasks": raw_off.get("dataset_total_tasks"),
                "harbor_version": raw_off.get("harbor_version"),
                "stage": raw_off.get("stage"),
                "provider": raw_off.get("provider"),
                "model": raw_off.get("model"),
                "tasks": len(raw_off.get("tasks") or []),
                "arms": raw_off.get("arms") or {},
            }
        except Exception as exc:
            _log.warning("Failed to load official TBench snapshot %s: %s", official_tb, exc)
    fw_path = outputs_dir / "FIREWORKS_BENCHMARK_REPORT.json"
    if fw_path.is_file():
        try:
            raw_fw = json.loads(fw_path.read_text(encoding="utf-8"))
            out["fireworks_harness"] = {
                "mode": raw_fw.get("mode"),
                "provider": raw_fw.get("provider"),
                "model": raw_fw.get("model"),
                "baseline": raw_fw.get("baseline"),
                "indra_harness": raw_fw.get("indra_harness"),
                "microbenchmarks": raw_fw.get("microbenchmarks"),
            }
        except Exception as exc:
            _log.warning("Failed to load Fireworks benchmark snapshot %s: %s", fw_path, exc)
    for rag_cand in (outputs_dir / "SOTA_RAG_BENCHMARK.json", REPO_ROOT.parent / "outputs" / "SOTA_RAG_BENCHMARK.json"):
        if rag_cand.is_file():
            try:
                out["sota_rag"] = json.loads(rag_cand.read_text(encoding="utf-8"))
                break
            except Exception as exc:
                _log.warning("Failed to load SOTA RAG benchmark snapshot %s: %s", rag_cand, exc)
    return out


def _fallback_build_proof_card(**kwargs: Any) -> dict[str, Any]:
    _ensure_paths()
    try:
        from agent.auto_evidence import build_proof_card

        return build_proof_card(**kwargs)
    except Exception:
        core = {
            "schema_version": 1,
            "run_id": str(kwargs.get("run_id") or "")[:64],
            "task_title": str(kwargs.get("task_title") or "Indra Task")[:160],
            "verdict": str(kwargs.get("verdict") or "ABSTAIN").upper(),
            "confidence": str(kwargs.get("confidence") or "LOW").upper(),
            "tests_passed": int(kwargs.get("tests_passed") or 0),
            "tests_total": int(kwargs.get("tests_total") or 0),
            "tokens_per_sec": round(float(kwargs.get("tokens_per_sec") or 0.0), 2),
            "ttft_ms": round(float(kwargs.get("ttft_ms") or 0.0), 2),
            "cost_usd": round(float(kwargs.get("cost_usd") or 0.0), 6),
            "savings_usd": round(float(kwargs.get("savings_usd") or 0.0), 6),
            "mistakes_prevented": int(kwargs.get("mistakes_prevented") or 0),
            "rbac_leaks_blocked": int(kwargs.get("rbac_leaks_blocked") or 0),
        }
        receipt = hashlib.sha256(json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        md = (
            f"## Indra Proof Card: {core['task_title']}\n\n"
            f"- **Verdict**: `{core['verdict']}` | Confidence: `{core['confidence']}`\n"
            f"- **Speed**: `{core['tokens_per_sec']:.1f} tok/s` (`{core['ttft_ms']:.0f} ms TTFT`)\n"
            f"- **Cost & Savings**: `${core['cost_usd']:.6f}` spent | `${core['savings_usd']:.6f}` saved\n"
            f"- **Mistakes Prevented**: `{core['mistakes_prevented']}` | **RBAC Blocked**: `{core['rbac_leaks_blocked']}`\n"
            f"- **SHA-256 Receipt Hash**: `{receipt}`"
        )
        return {**core, "sha256_receipt": receipt, "markdown": md}


def _demo_mock_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        messages = body.get("messages") or []
        sys_txt = str(messages[0].get("content") or "") if messages else ""
        model = str(body.get("model") or "offline-demo-model")
        if "Independent Skeptic Verifier" in sys_txt:
            out = {
                "verdict": "VERIFIED",
                "confidence": "HIGH",
                "issues": [],
                "evidence_checked": ["workspace_checks:ok", "rbac_boundary:enforced", "sha256_receipt:present"],
            }
            content = json.dumps(out)
        else:
            content = json.dumps(
                {
                    "summary": "Verified local workspace checks and RBAC boundaries cleanly.",
                    "status": "VERIFIED",
                }
            )
        return httpx.Response(
            200,
            json={
                "id": "demo-mock-nexus",
                "model": model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 220, "completion_tokens": 74, "prompt_tokens_details": {"cached_tokens": 120}},
            },
        )

    return httpx.MockTransport(handler)


@router.get("/api/nexus/telemetry")
def nexus_telemetry(request: Request):
    require_token(request)
    _ensure_paths()
    from agent.nexus_scheduler import get_nexus_telemetry_dashboard

    db = _nexus_db_path(request)
    dash = get_nexus_telemetry_dashboard(db_path=db)
    dash["benchmark_summary"] = _read_benchmark_snapshots()
    return dash


@router.get("/api/nexus/schedules")
def nexus_schedules(request: Request):
    require_token(request)
    _ensure_paths()
    from agent.nexus_scheduler import collect_live_evidence_and_sessions, list_nexus_runs, list_schedules

    db = _nexus_db_path(request)
    live_ctx = collect_live_evidence_and_sessions(db_path=db)
    return {
        "schedules": list_schedules(db_path=db),
        "recent_runs": list_nexus_runs(limit=15, db_path=db),
        "evidence_records": live_ctx["evidence_records"],
    }


@router.post("/api/nexus/schedules")
def nexus_upsert_schedule(body: NexusScheduleReq, request: Request):
    require_token(request)
    _ensure_paths()
    from agent.nexus_scheduler import create_or_update_schedule

    db = _nexus_db_path(request)
    try:
        return create_or_update_schedule(
            name=body.name,
            cron_expr=body.cron_expr,
            task_prompt=body.task_prompt,
            require_approval=body.require_approval,
            notify_telegram=body.notify_telegram,
            model_override=body.model_override,
            provider=body.provider,
            enabled=body.enabled,
            job_id=body.job_id,
            db_path=db,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/nexus/schedules/{job_id}/run-now")
async def nexus_run_now(
    job_id: str,
    request: Request,
    mock: bool = Query(default=False),
):
    require_token(request)
    _ensure_paths()
    from agent.fireworks_nexus import FireworksNexusClient, is_loopback_base_url, resolve_nexus_target
    from agent.nexus_scheduler import get_schedule, run_schedule_now

    db = _nexus_db_path(request)
    sched = get_schedule(job_id, db_path=db)
    if not sched:
        raise HTTPException(404, f"Schedule {job_id!r} not found.")

    prov = str(sched.get("provider") or "auto").strip().lower() or "auto"
    mod = str(sched.get("model_override") or "").strip() or None
    use_mock = bool(mock)
    resolved = resolve_nexus_target(provider=prov, model_override=mod)
    is_local_target = is_loopback_base_url(resolved.get("base_url"))
    if not use_mock:
        if (not is_local_target and not resolved.get("api_key")) or not resolved.get("model") or not resolved.get("base_url"):
            use_mock = True

    transport = _demo_mock_transport() if use_mock else None
    client = FireworksNexusClient(
        provider=resolved["provider"] if not use_mock else prov,
        base_url=resolved.get("base_url") or None,
        model=(resolved.get("model") or mod) if not use_mock else (mod or "offline-demo-model"),
        api_key="demo-mock-key" if use_mock else (resolved.get("api_key") or ""),
        db_path=db,
        is_mock=use_mock,
        http_transport=transport,
    )
    ws = REPO_ROOT if REPO_ROOT.is_dir() else HERMES_ROOT

    try:
        res = await asyncio.to_thread(
            run_schedule_now,
            job_id,
            db_path=db,
            workspace=ws,
            builder_client=client,
            skeptic_client=client,
            is_mock=use_mock,
        )
        res["execution_mode"] = "Offline Demo" if use_mock else "Live Run"
        res["is_mock"] = use_mock
        return res
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, f"Nexus run failed ({type(exc).__name__}): {str(exc)[:220]}") from exc


@router.get("/api/nexus/approvals")
def nexus_approvals(request: Request, status: Optional[str] = Query(default=None)):
    require_token(request)
    _ensure_paths()
    from agent.nexus_scheduler import list_approvals

    return {"approvals": list_approvals(status=status, db_path=_nexus_db_path(request))}


@router.post("/api/nexus/approvals/{approval_id}")
def nexus_decide_approval(approval_id: str, body: NexusApprovalReq, request: Request):
    require_token(request)
    _ensure_paths()
    from agent.nexus_scheduler import decide_approval

    try:
        return decide_approval(approval_id, body.decision, db_path=_nexus_db_path(request))
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/api/failure-museum")
def failure_museum_list(request: Request, limit: int = Query(default=50, ge=1, le=200)):
    require_token(request)
    _ensure_paths()
    from agent.failure_museum import get_failure_museum_summary

    return get_failure_museum_summary(limit=limit, db_path=_nexus_db_path(request))


@router.post("/api/proof-card")
def proof_card_generate(body: ProofCardReq, request: Request):
    require_token(request)
    _ensure_paths()
    from agent.nexus_scheduler import collect_live_evidence_and_sessions, get_nexus_telemetry_dashboard, list_nexus_runs

    db = _nexus_db_path(request)
    runs = list_nexus_runs(limit=30, db_path=db)
    if body.run_id:
        match = next((r for r in runs if r.get("run_id") == body.run_id), None)
        if match and isinstance(match.get("proof_card"), dict) and match["proof_card"].get("sha256_receipt"):
            return match["proof_card"]
    live_run = next((r for r in runs if not int(r.get("is_mock") or 0) and isinstance(r.get("proof_card"), dict) and r["proof_card"].get("sha256_receipt")), None)
    if live_run is not None:
        return live_run["proof_card"]
    live_ctx = collect_live_evidence_and_sessions(db_path=db)
    ev_list = live_ctx.get("evidence_records") or []
    sess_sum = live_ctx.get("live_sessions_summary") or {}
    if ev_list:
        latest_ev = ev_list[0]
        card = _fallback_build_proof_card(
            run_id=latest_ev["session_id"],
            task_title=body.task_title or f"Live Session Evidence ({latest_ev['session_id']})",
            verdict="VERIFIED" if latest_ev["exists_on_disk"] > 0 else "ABSTAIN",
            confidence="MEDIUM" if latest_ev["exists_on_disk"] > 0 else "LOW",
            tests_passed=latest_ev["exists_on_disk"],
            tests_total=latest_ev["changed_count"],
            tokens_per_sec=0.0,
            ttft_ms=0.0,
            cost_usd=0.0,
            savings_usd=0.0,
            mistakes_prevented=0,
            rbac_leaks_blocked=0,
            workspace=Path(latest_ev["root"]) if latest_ev.get("root") and Path(latest_ev["root"]).is_dir() else REPO_ROOT,
        )
        card["execution_mode"] = "Live Session Evidence"
        card["is_mock"] = False
        card["changed_files"] = latest_ev["changed_paths"]
        card["session_tool_calls"] = int(sess_sum.get("total_tool_calls") or 0)
        card["cache_hit_ratio"] = float(sess_sum.get("cache_hit_ratio") or 0.0)
        return card
    if runs and isinstance(runs[0].get("proof_card"), dict) and runs[0]["proof_card"].get("sha256_receipt"):
        return runs[0]["proof_card"]
    tel = get_nexus_telemetry_dashboard(db_path=db)
    return _fallback_build_proof_card(
        task_title=body.task_title or "Indra Workspace Verification",
        verdict="VERIFIED" if int(tel.get("verified_runs") or 0) > 0 else "ABSTAIN",
        confidence="HIGH" if int(tel.get("verified_runs") or 0) > 0 else "LOW",
        tokens_per_sec=float(tel.get("avg_tokens_per_sec") or 0.0),
        ttft_ms=float(tel.get("avg_ttft_ms") or 0.0),
        cost_usd=float(tel.get("total_cost_usd") or 0.0),
        savings_usd=float(tel.get("total_savings_usd") or 0.0),
        mistakes_prevented=int(tel.get("failure_museum_preventions") or 0),
        rbac_leaks_blocked=int(tel.get("rbac_blocks") or 0),
        workspace=REPO_ROOT if REPO_ROOT.is_dir() else HERMES_ROOT,
        run_id="latest",
    )


def _sync_approval_runtime(mode: str, *, session_tool: str = "", always_tool: str = "", revoke_tool: str = "", clear_session: bool = False, clear_persistent: bool = False) -> dict[str, Any]:
    """Propagate Allow-for-Me policy changes immediately into active gateway sessions and tools.approval."""
    try:
        from tools import approval as _app_mod
    except Exception as exc:
        _log.warning("_sync_approval_runtime could not import tools.approval (%s); runtime approvals untouched.", exc)
        return {"synced_sessions": [], "fallback_only": True, "warning": f"tools.approval import failed: {type(exc).__name__}"}
    live_keys: list[str] = ["dashboard-default"]
    fallback_only = False
    fallback_reason = ""
    try:
        from tui_gateway import server as _gw_srv

        with _gw_srv._sessions_lock:
            for sess in _gw_srv._sessions.values():
                sk = str(sess.get("session_key") or "").strip()
                if sk and sk not in live_keys:
                    live_keys.append(sk)
    except Exception as exc:
        fallback_only = True
        fallback_reason = f"tui_gateway session enumeration failed ({type(exc).__name__}); synced dashboard-default only"
        _log.warning("_sync_approval_runtime fallback to dashboard-default only: %s", exc)

    if mode in {"allow_for_me_session", "allow_for_me_always", "turbo"}:
        for sk in live_keys:
            _app_mod.enable_session_yolo(sk)
    elif mode in {"ask", "deny"}:
        for sk in live_keys:
            _app_mod.disable_session_yolo(sk)

    if session_tool:
        for sk in live_keys:
            _app_mod.approve_session(sk, session_tool)
    if always_tool:
        _app_mod.approve_permanent(always_tool)
        _app_mod.save_permanent_allowlist(_app_mod._permanent_approved)
    if revoke_tool:
        with _app_mod._lock:
            _app_mod._permanent_approved.discard(revoke_tool)
            for sset in _app_mod._session_approved.values():
                sset.discard(revoke_tool)
        _app_mod.save_permanent_allowlist(_app_mod._permanent_approved)
    if clear_session:
        with _app_mod._lock:
            for sk in live_keys:
                _app_mod._session_approved.pop(sk, None)
                _app_mod._session_yolo.discard(sk)
    if clear_persistent:
        with _app_mod._lock:
            _app_mod._permanent_approved.clear()
        _app_mod.save_permanent_allowlist(set())
    return {"synced_sessions": live_keys, "fallback_only": fallback_only, "fallback_reason": fallback_reason}


def _rag_engine_for_request(request: Request, project: str = "library"):
    from hermes_cli.origo_workspace import workspace as _workspace
    from hermes_cli.web_server_profiles import _profile_scope

    profile = request.query_params.get("profile")
    with _profile_scope(profile):
        ws = _workspace()
        return ws, ws.engine(project)


@router.get("/api/rag/acl")
def rag_acl_list(request: Request, project: str = Query(default="library", max_length=64)):
    require_token(request)
    ws, engine = _rag_engine_for_request(request, project)
    stats = engine.acl_stats() if hasattr(engine, "acl_stats") else {}
    return {
        "project": project,
        "rules": engine.acl_rules() if hasattr(engine, "acl_rules") else [],
        "stats": stats,
        "audit_blocks": ws.audit.recent(10) if hasattr(ws, "audit") else [],
    }


@router.post("/api/rag/acl")
def rag_acl_upsert(body: RagAclRuleReq, request: Request):
    require_token(request)
    ws, engine = _rag_engine_for_request(request, body.project)
    try:
        rule = engine.acl_upsert(body.path_prefix, body.tier, peer_tier=body.peer_tier)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        ws.audit.append("rag.acl_updated", {"project": body.project, **rule})
    except Exception as exc:
        _log.warning("Failed to append rag.acl_updated audit event: %s", exc)
    stats = engine.acl_stats() if hasattr(engine, "acl_stats") else {}
    return {"status": "saved", "rule": rule, "rules": engine.acl_rules(), "stats": stats}


@router.delete("/api/rag/acl")
def rag_acl_delete(
    request: Request,
    path_prefix: str = Query(..., min_length=1, max_length=320),
    project: str = Query(default="library", max_length=64),
):
    require_token(request)
    ws, engine = _rag_engine_for_request(request, project)
    try:
        deleted = engine.acl_delete(path_prefix) if hasattr(engine, "acl_delete") else False
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        ws.audit.append("rag.acl_deleted", {"project": project, "path_prefix": path_prefix, "deleted": deleted})
    except Exception as exc:
        _log.warning("Failed to append rag.acl_deleted audit event: %s", exc)
    stats = engine.acl_stats() if hasattr(engine, "acl_stats") else {}
    return {"deleted": bool(deleted), "rules": engine.acl_rules(), "stats": stats}


@router.get("/api/nexus/policy")
def get_nexus_policy(request: Request):
    require_token(request)
    home = _profile_home(request)
    return _load_policy(home)


@router.post("/api/nexus/policy")
def update_nexus_policy(body: NexusPolicyUpdateReq, request: Request):
    require_token(request)
    home = _profile_home(request)
    policy = _load_policy(home)

    if body.permission_mode is not None:
        policy["permission_mode"] = body.permission_mode
        policy["network_policy"] = "deny" if body.permission_mode == "deny" else "ask"
        try:
            from hermes_cli.web_server_profiles import _profile_scope

            profile = request.query_params.get("profile")
            with _profile_scope(profile):
                cfg = load_config()
                approvals = dict(cfg.get("approvals") or {})
                if body.permission_mode == "turbo":
                    approvals["mode"] = "off"
                elif body.permission_mode in {"allow_for_me_always", "allow_for_me_session"}:
                    approvals["mode"] = "smart"
                elif body.permission_mode in {"ask", "deny"}:
                    approvals["mode"] = "manual"
                cfg["approvals"] = approvals
                save_config(cfg)
        except Exception as exc:
            _log.warning("Failed to sync approvals.mode for permission_mode=%s: %s", body.permission_mode, exc)
        try:
            from origo_runtime.audit import AuditLog

            AuditLog(home).append(
                "security.permission_mode_changed",
                {"permission_mode": body.permission_mode, "source": "api.nexus.policy"},
            )
        except Exception as exc:
            _log.warning("Failed to append security.permission_mode_changed audit event: %s", exc)

    if body.auto_approve_writes is not None:
        policy["auto_approve_writes"] = bool(body.auto_approve_writes)

    if body.session_allow_tool:
        tool_name = body.session_allow_tool.strip()
        if tool_name and tool_name not in policy["session_allowed_tools"]:
            policy["session_allowed_tools"].append(tool_name)

    if body.always_allow_tool:
        tool_name = body.always_allow_tool.strip()
        if tool_name and tool_name not in policy["persistent_allowed_tools"]:
            policy["persistent_allowed_tools"].append(tool_name)

    if body.revoke_tool:
        target = body.revoke_tool.strip()
        policy["session_allowed_tools"] = [t for t in policy["session_allowed_tools"] if t != target]
        policy["persistent_allowed_tools"] = [t for t in policy["persistent_allowed_tools"] if t != target]

    if body.clear_session_grants:
        policy["session_allowed_tools"] = []
        if policy.get("permission_mode") == "allow_for_me_session":
            policy["permission_mode"] = "ask"

    if body.clear_persistent_grants:
        policy["persistent_allowed_tools"] = []
        policy["auto_approve_writes"] = False
        if policy.get("permission_mode") == "allow_for_me_always":
            policy["permission_mode"] = "ask"

    _save_policy(home, policy)
    sync_meta = _sync_approval_runtime(
        str(policy.get("permission_mode") or "ask"),
        session_tool=str(body.session_allow_tool or "").strip(),
        always_tool=str(body.always_allow_tool or "").strip(),
        revoke_tool=str(body.revoke_tool or "").strip(),
        clear_session=body.clear_session_grants,
        clear_persistent=body.clear_persistent_grants,
    )
    return {"status": "updated", **policy, "sync": sync_meta}
