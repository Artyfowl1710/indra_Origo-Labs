"""Local-to-Cloud Scheduled Task Runner (Phase 5, Component 2).

Coordinates:
  Step A: RBAC-safe local workspace + RAG context (via origo_runtime/rag.py + origo_runtime/rag_acl.py;
          denied excluded at SQL level, execute_without_view strips raw text)
  Step B: Top-3 Failure Museum guardrail injection
  Step C: Builder pass on Fireworks Nexus (or compatible/local endpoint)
  Step D: Independent Skeptic Verifier pass (1 bounded auto-fix retry; ABSTAIN fallback)
  Step E: Signed SHA-256 EVIDENCE.md + Shareable Proof Card
  Step F: Push Proof Card or 1-tap Approval Card to Telegram and record in state.db
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import uuid
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

from .failure_museum import (
    ensure_failure_museum_table,
    format_guardrail_block,
    mark_lessons_prevented,
    recall_lessons,
)
from .fireworks_nexus import (
    FireworksNexusClient,
    get_env_or_dotenv,
    open_state_db,
)
from .skeptic_verifier import SkepticVerifier, run_builder_with_skeptic

try:
    from croniter import croniter
except Exception:  # pragma: no cover
    croniter = None


def _ensure_repo_app_on_path() -> None:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "origo_runtime" / "rag_acl.py").is_file():
            if str(parent) not in sys.path:
                sys.path.insert(0, str(parent))
            break


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_cron_expression(cron_expr: str) -> str:
    """Validate cron_expr (5-field cron, @once, or manual) and return ISO next_run_at."""
    expr = str(cron_expr or "").strip()
    if not expr:
        raise ValueError("cron_expr must not be empty.")
    low = expr.lower()
    if low in {"manual", "@once", "once"}:
        return ""
    if croniter is None:
        parts = expr.split()
        if len(parts) != 5:
            raise ValueError("cron_expr must have 5 space-separated fields (or @once / manual).")
        return _utc_now()
    if not croniter.is_valid(expr):
        raise ValueError(f"Invalid cron expression: {expr!r}")
    base = datetime.now(timezone.utc)
    nxt = croniter(expr, base).get_next(datetime)
    return nxt.isoformat()


def ensure_nexus_scheduler_tables(conn: sqlite3.Connection) -> None:
    """Gentle idempotent migration for nexus_schedules, nexus_runs, nexus_approvals."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS nexus_schedules (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            cron_expr TEXT NOT NULL,
            task_prompt TEXT NOT NULL,
            require_approval INTEGER NOT NULL DEFAULT 1,
            notify_telegram INTEGER NOT NULL DEFAULT 1,
            model_override TEXT NOT NULL DEFAULT '',
            provider TEXT NOT NULL DEFAULT 'fireworks',
            enabled INTEGER NOT NULL DEFAULT 1,
            next_run_at TEXT NOT NULL DEFAULT '',
            last_run_at TEXT NOT NULL DEFAULT '',
            last_run_id TEXT NOT NULL DEFAULT '',
            last_status TEXT NOT NULL DEFAULT 'scheduled',
            cron_job_id TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS nexus_runs (
            run_id TEXT PRIMARY KEY,
            schedule_id TEXT NOT NULL DEFAULT '',
            task_title TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'completed',
            verdict TEXT NOT NULL DEFAULT 'ABSTAIN',
            confidence TEXT NOT NULL DEFAULT 'LOW',
            tokens_per_sec REAL NOT NULL DEFAULT 0.0,
            ttft_ms REAL NOT NULL DEFAULT 0.0,
            cost_usd REAL NOT NULL DEFAULT 0.0,
            savings_usd REAL NOT NULL DEFAULT 0.0,
            mistakes_prevented INTEGER NOT NULL DEFAULT 0,
            rbac_leaks_blocked INTEGER NOT NULL DEFAULT 0,
            evidence_path TEXT NOT NULL DEFAULT '',
            sha256_receipt TEXT NOT NULL DEFAULT '',
            proof_card_json TEXT NOT NULL DEFAULT '{}',
            telegram_status TEXT NOT NULL DEFAULT 'not_requested',
            approval_id TEXT NOT NULL DEFAULT '',
            is_mock INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    existing_runs_cols = {row[1] for row in conn.execute("PRAGMA table_info(nexus_runs)").fetchall()}
    if "is_mock" not in existing_runs_cols:
        conn.execute("ALTER TABLE nexus_runs ADD COLUMN is_mock INTEGER NOT NULL DEFAULT 0")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS nexus_approvals (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            schedule_id TEXT NOT NULL DEFAULT '',
            action_summary TEXT NOT NULL,
            proposed_changes_json TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
            callback_token TEXT NOT NULL DEFAULT '',
            decided_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_nexus_runs_created ON nexus_runs(created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_nexus_approvals_status ON nexus_approvals(status, created_at DESC)")
    conn.commit()


def create_or_update_schedule(
    *,
    name: str,
    cron_expr: str,
    task_prompt: str,
    require_approval: bool = True,
    notify_telegram: bool = True,
    model_override: str = "",
    provider: str = "auto",
    enabled: bool = True,
    job_id: str | None = None,
    sync_hermes_cron: bool = False,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Create or update a local-to-Nexus scheduled job in state.db."""
    clean_name = str(name or "").strip()[:120]
    clean_prompt = str(task_prompt or "").strip()[:4000]
    if not clean_name:
        raise ValueError("Schedule name must not be empty.")
    if not clean_prompt:
        raise ValueError("task_prompt must not be empty.")
    next_run_at = validate_cron_expression(cron_expr)
    jid = str(job_id or hashlib.sha256(clean_name.lower().encode("utf-8")).hexdigest()[:12])
    now = _utc_now()
    cron_job_id = ""

    if sync_hermes_cron:
        with suppress(Exception):
            hermes_root = Path(__file__).resolve().parent.parent
            if str(hermes_root) not in sys.path:
                sys.path.insert(0, str(hermes_root))
            from cron.jobs import create_job as _hermes_create_job
            created = _hermes_create_job(
                prompt=clean_prompt,
                schedule=cron_expr,
                name=f"nexus:{clean_name}",
                deliver="telegram" if notify_telegram else "local",
            )
            cron_job_id = str((created or {}).get("id") or "")

    conn = open_state_db(db_path)
    try:
        ensure_nexus_scheduler_tables(conn)
        existing = conn.execute("SELECT created_at, cron_job_id FROM nexus_schedules WHERE id = ?", (jid,)).fetchone()
        created_at = existing["created_at"] if existing else now
        if not cron_job_id and existing:
            cron_job_id = existing["cron_job_id"]
        conn.execute(
            """
            INSERT INTO nexus_schedules (
                id, name, cron_expr, task_prompt, require_approval, notify_telegram,
                model_override, provider, enabled, next_run_at, cron_job_id,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                cron_expr = excluded.cron_expr,
                task_prompt = excluded.task_prompt,
                require_approval = excluded.require_approval,
                notify_telegram = excluded.notify_telegram,
                model_override = excluded.model_override,
                provider = excluded.provider,
                enabled = excluded.enabled,
                next_run_at = excluded.next_run_at,
                cron_job_id = COALESCE(NULLIF(excluded.cron_job_id, ''), nexus_schedules.cron_job_id),
                updated_at = excluded.updated_at
            """,
            (
                jid, clean_name, str(cron_expr).strip()[:64], clean_prompt,
                1 if require_approval else 0, 1 if notify_telegram else 0,
                str(model_override or "").strip()[:160],
                str(provider or "auto").strip()[:64],
                1 if enabled else 0, next_run_at, cron_job_id, created_at, now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM nexus_schedules WHERE id = ?", (jid,)).fetchone()
        return _schedule_row_to_dict(dict(row))
    finally:
        conn.close()


def _schedule_row_to_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        **row,
        "require_approval": bool(row.get("require_approval")),
        "notify_telegram": bool(row.get("notify_telegram")),
        "enabled": bool(row.get("enabled")),
    }


def list_schedules(db_path: str | Path | None = None) -> list[dict[str, Any]]:
    conn = open_state_db(db_path)
    try:
        ensure_nexus_scheduler_tables(conn)
        rows = conn.execute("SELECT * FROM nexus_schedules ORDER BY updated_at DESC").fetchall()
        return [_schedule_row_to_dict(dict(r)) for r in rows]
    finally:
        conn.close()


def get_schedule(job_id: str, db_path: str | Path | None = None) -> dict[str, Any] | None:
    conn = open_state_db(db_path)
    try:
        ensure_nexus_scheduler_tables(conn)
        row = conn.execute("SELECT * FROM nexus_schedules WHERE id = ?", (job_id,)).fetchone()
        return _schedule_row_to_dict(dict(row)) if row else None
    finally:
        conn.close()


def list_nexus_runs(limit: int = 30, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    conn = open_state_db(db_path)
    try:
        ensure_nexus_scheduler_tables(conn)
        rows = conn.execute(
            "SELECT * FROM nexus_runs ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            try:
                item["proof_card"] = json.loads(item.get("proof_card_json") or "{}")
            except ValueError:
                item["proof_card"] = {}
            out.append(item)
        return out
    finally:
        conn.close()


def list_approvals(status: str | None = None, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    conn = open_state_db(db_path)
    try:
        ensure_nexus_scheduler_tables(conn)
        if status:
            rows = conn.execute(
                "SELECT * FROM nexus_approvals WHERE status = ? ORDER BY created_at DESC LIMIT 100",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM nexus_approvals ORDER BY created_at DESC LIMIT 100").fetchall()
        out = []
        for r in rows:
            item = dict(r)
            try:
                item["proposed_changes"] = json.loads(item.get("proposed_changes_json") or "[]")
            except ValueError:
                item["proposed_changes"] = []
            out.append(item)
        return out
    finally:
        conn.close()


def decide_approval(approval_id: str, decision: str, db_path: str | Path | None = None) -> dict[str, Any]:
    dec = str(decision or "").strip().lower()
    if dec not in {"approved", "rejected", "approve", "reject"}:
        raise ValueError("Decision must be approve/approved or reject/rejected.")
    final_status = "approved" if dec.startswith("approve") else "rejected"
    now = _utc_now()
    conn = open_state_db(db_path)
    try:
        ensure_nexus_scheduler_tables(conn)
        row = conn.execute("SELECT * FROM nexus_approvals WHERE id = ?", (approval_id,)).fetchone()
        if not row:
            raise KeyError(f"Approval {approval_id!r} not found.")
        if row["status"] != "pending":
            raise ValueError(f"Approval {approval_id!r} is already {row['status']}.")
        conn.execute(
            "UPDATE nexus_approvals SET status = ?, decided_at = ? WHERE id = ?",
            (final_status, now, approval_id),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM nexus_approvals WHERE id = ?", (approval_id,)).fetchone()
        return dict(updated)
    finally:
        conn.close()


def send_telegram_notification(
    text: str,
    *,
    reply_markup: dict[str, Any] | None = None,
    chat_id: str | None = None,
    bot_token: str | None = None,
    http_transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Push a Proof Card or 1-tap Approval Card to Telegram safely without touching gateway polling."""
    token = (bot_token if bot_token is not None else get_env_or_dotenv("TELEGRAM_BOT_TOKEN")).strip()
    target_chat = (chat_id or "").strip()
    if not target_chat:
        raw_allowed = get_env_or_dotenv("TELEGRAM_ALLOWED_USERS")
        for part in raw_allowed.split(","):
            cand = part.strip()
            if cand and cand.lstrip("-").isdigit():
                target_chat = cand
                break
    if not token or not target_chat:
        return {"sent": False, "status": "skipped_not_configured"}

    payload: dict[str, Any] = {
        "chat_id": target_chat,
        "text": str(text or "")[:3800],
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup

    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        with httpx.Client(timeout=10.0, transport=http_transport, follow_redirects=False) as client:
            resp = client.post(url, json=payload)
            if resp.status_code >= 400:
                return {"sent": False, "status": f"http_{resp.status_code}"}
            data = resp.json() if resp.content else {}
            ok = bool(data.get("ok", True))
            return {"sent": ok, "status": "sent" if ok else "api_rejected", "chat_id": target_chat}
    except Exception as exc:
        return {"sent": False, "status": f"error_{type(exc).__name__}"}


def gather_rbac_safe_context(
    query: str,
    *,
    rag_engine: Any = None,
    workspace: Path | None = None,
    session_id: str = "",
) -> dict[str, Any]:
    """Step A: gather local RAG + workspace context enforcing Phase 4C SQL + EWV isolation."""
    _ensure_repo_app_on_path()
    rbac_leaks_blocked = 0
    ewv_citations: list[dict[str, Any]] = []
    rag_context_text = ""
    citations_count = 0

    if rag_engine is not None and str(query or "").strip():
        try:
            with rag_engine._connection() as conn:
                if getattr(rag_engine, "_acl", None) is not None:
                    denied_ids, ewv_ids, _ = rag_engine._acl.sql_visibility_partition(conn, session_id)
                else:
                    denied_ids, ewv_ids = set(), set()
            rbac_leaks_blocked = len(denied_ids) + len(ewv_ids)
            res = rag_engine.context_for_query(query[:600], limit=6, session_id=session_id)
            safe_blocks = []
            for row in res.get("results") or []:
                tier = row.get("acl_tier")
                if tier == "denied":
                    continue
                if tier == "execute_without_view":
                    # Enforce absolute secret boundary: raw text MUST remain stripped before cloud burst.
                    ewv_citations.append({
                        "citation_id": row.get("citation_id"),
                        "filename": row.get("filename"),
                        "text_sha256_16": row.get("text_sha256_16"),
                        "acl_tier": "execute_without_view",
                    })
                    safe_blocks.append(
                        f"[{row.get('citation_id')}] Source: {row.get('filename')} "
                        f"(execute_without_view: raw text redacted locally, sha256_16={row.get('text_sha256_16')})"
                    )
                else:
                    citations_count += 1
                    safe_blocks.append(
                        f"[{row.get('citation_id')}] Source: {row.get('filename')}\n{row.get('text', '')[:1200]}"
                    )
            rag_context_text = "\n\n---\n\n".join(safe_blocks)[:6000]
        except Exception:
            rag_context_text = ""

    ws_hashes: list[dict[str, Any]] = []
    if workspace:
        ws = Path(workspace).resolve()
        if ws.is_dir():
            for child in sorted(ws.iterdir())[:20]:
                if child.is_file() and child.name.lower() not in {".env", "auth.json"} and child.suffix.lower() not in {".pem", ".key"}:
                    try:
                        h = hashlib.sha256(child.read_bytes()).hexdigest()
                        ws_hashes.append({"path": child.name, "exists": True, "bytes": child.stat().st_size, "sha256": h})
                    except OSError:
                        continue

    return {
        "rag_context": rag_context_text,
        "rbac_leaks_blocked": rbac_leaks_blocked,
        "ewv_citations": ewv_citations,
        "citations_count": citations_count,
        "workspace_files": ws_hashes,
    }


def _emit_evidence_and_proof_card(
    *,
    run_id: str,
    task_title: str,
    workspace: Path,
    builder_res: dict[str, Any],
    skeptic_res: dict[str, Any],
    artifact_files: list[str],
    telemetry: dict[str, Any],
    mistakes_prevented: int,
    rbac_leaks_blocked: int,
    test_runs: list[dict[str, Any]],
    is_mock: bool = False,
) -> tuple[Path, dict[str, Any]]:
    _ensure_repo_app_on_path()
    from .auto_evidence import build_proof_card, emit_evidence

    run_summary = {
        "run_id": run_id,
        "status": "completed" if skeptic_res.get("verdict") == "VERIFIED" else "abstained",
        "model": telemetry.get("model") or "fireworks-nexus",
        "profile": telemetry.get("provider") or "fireworks",
        "duration_ms": telemetry.get("generation_time_ms") or 0.0,
        "steps": skeptic_res.get("attempts", 1),
        "tool_calls": len(builder_res.get("ground_truth", {}).get("tool_outputs", [])),
        "trace": builder_res.get("ground_truth", {}).get("tool_outputs", []),
    }
    ev_path = emit_evidence(run_summary, artifact_files, workspace, usage=telemetry)

    tests_passed = sum(int(t.get("passed") or 0) for t in test_runs)
    tests_total = sum(int(t.get("passed") or 0) + int(t.get("failed") or 0) for t in test_runs)
    if tests_total == 0 and test_runs:
        tests_total = len(test_runs)
        tests_passed = sum(1 for t in test_runs if t.get("exit_code") == 0)

    proof_card = build_proof_card(
        task_title=task_title,
        verdict=skeptic_res.get("verdict", "ABSTAIN"),
        confidence=skeptic_res.get("confidence", "LOW"),
        tests_passed=tests_passed,
        tests_total=tests_total,
        tokens_per_sec=float(telemetry.get("tokens_per_sec") or 0.0),
        ttft_ms=float(telemetry.get("ttft_ms") or 0.0),
        cost_usd=float(telemetry.get("estimated_cost_usd") or 0.0),
        savings_usd=float(telemetry.get("estimated_savings_usd") or 0.0),
        mistakes_prevented=mistakes_prevented,
        rbac_leaks_blocked=rbac_leaks_blocked,
        artifact_files=artifact_files + [ev_path.name],
        workspace=workspace,
        run_id=run_id,
        provider=str(telemetry.get("provider") or "fireworks"),
        model=str(telemetry.get("model") or ""),
        evidence_checked=list(skeptic_res.get("evidence_checked") or []),
        issues=list(skeptic_res.get("issues") or []),
        is_mock=is_mock,
    )
    return ev_path, proof_card


def run_schedule_now(
    job_id: str,
    *,
    db_path: str | Path | None = None,
    rag_engine: Any = None,
    workspace: str | Path | None = None,
    builder_client: FireworksNexusClient | None = None,
    skeptic_client: FireworksNexusClient | None = None,
    checks_fn: Callable[[Path, dict[str, Any]], dict[str, Any]] | None = None,
    session_id: str = "",
    telegram_transport: httpx.BaseTransport | None = None,
    allow_telegram: bool = True,
    is_mock: bool = False,
) -> dict[str, Any]:
    """Execute Steps A-F for a scheduled (or demo-triggered) Nexus task."""
    schedule = get_schedule(job_id, db_path=db_path)
    if schedule is None:
        raise KeyError(f"Schedule {job_id!r} not found.")

    run_id = f"nx_{uuid.uuid4().hex[:14]}"
    ws = Path(workspace or os.getenv("INDRA_WORKSPACE", "./workspace")).expanduser().resolve()
    ws.mkdir(parents=True, exist_ok=True)
    provider_name = schedule.get("provider") or "auto"
    model_override = schedule.get("model_override") or None
    mock_run = bool(is_mock or (builder_client and getattr(builder_client, "is_mock", False)))

    # Step A: RBAC-safe RAG & workspace gathering
    ctx = gather_rbac_safe_context(
        schedule["task_prompt"],
        rag_engine=rag_engine,
        workspace=ws,
        session_id=session_id,
    )

    # Step B: Recall Failure Museum lessons (strictly <= 300 tokens)
    lessons = recall_lessons(schedule["task_prompt"], limit=3, db_path=db_path)
    guardrail_block = format_guardrail_block(lessons, max_tokens=300)

    b_client = builder_client or FireworksNexusClient(
        provider=provider_name,
        model=model_override,
        db_path=db_path,
        is_mock=mock_run,
    )
    s_verifier = SkepticVerifier(
        client=skeptic_client or b_client,
        db_path=db_path,
        model_override=os.getenv("FIREWORKS_SKEPTIC_MODEL") or model_override,
        provider=provider_name,
        is_mock=mock_run,
    )

    builder_telemetry_rows: list[dict[str, Any]] = []

    def _builder_fn(goal_text: str, fix_issues: list[str] | None) -> dict[str, Any]:
        sys_msg = (
            "You are Indra Builder operating on Fireworks Nexus. "
            "Produce concise JSON with keys summary, proposed_changes (optional list), and checks_requested. "
            "Never expose restricted secrets.\n"
            + (guardrail_block + "\n" if guardrail_block else "")
        )
        user_msg = f"GOAL: {goal_text}\n"
        if ctx["rag_context"]:
            user_msg += f"\nLOCAL RBAC-SAFE CONTEXT:\n{ctx['rag_context']}\n"
        if fix_issues:
            user_msg += "\nSKEPTIC ISSUES TO FIX:\n" + "\n".join(f"- {i}" for i in fix_issues)
        comp = b_client.chat_completion(
            [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
            max_tokens=512,
            run_id=run_id,
            session_id=session_id,
            stream=False,
        )
        tel = comp.get("telemetry") or {}
        builder_telemetry_rows.append(tel)
        raw_ans = str((comp.get("message") or {}).get("content") or "")

        extra_checks = checks_fn(ws, {"answer": raw_ans, "attempt": 2 if fix_issues else 1}) if checks_fn else {}
        tool_outputs = list(extra_checks.get("tool_outputs") or [
            {"tool": "rbac_rag_context", "category": "ok", "duration_ms": 1.0,
             "result": {"citations": ctx["citations_count"], "rbac_leaks_blocked": ctx["rbac_leaks_blocked"]}}
        ])
        test_runs = list(extra_checks.get("test_runs") or [])
        disk_hashes = list(extra_checks.get("disk_hashes") or ctx["workspace_files"])
        proposed_changes = list(extra_checks.get("proposed_changes") or [])
        try:
            parsed_ans = json.loads(raw_ans)
            if isinstance(parsed_ans, dict) and isinstance(parsed_ans.get("proposed_changes"), list):
                proposed_changes.extend(parsed_ans["proposed_changes"])
        except ValueError:
            pass

        return {
            "answer": raw_ans,
            "telemetry": tel,
            "proposed_changes": proposed_changes,
            "ground_truth": {
                "tool_outputs": tool_outputs,
                "test_runs": test_runs,
                "disk_hashes": disk_hashes,
            },
        }

    # Step C & D: Builder + Independent Skeptic Verifier (max 1 retry)
    skeptic_outcome = run_builder_with_skeptic(
        goal=schedule["task_prompt"],
        builder_fn=_builder_fn,
        skeptic=s_verifier,
        run_id=run_id,
        session_id=session_id,
    )
    builder_res = skeptic_outcome.get("builder_result") or {}
    gt = builder_res.get("ground_truth") if isinstance(builder_res.get("ground_truth"), dict) else {}

    # Aggregate telemetry across Builder + Skeptic passes
    all_tels = [t for t in builder_telemetry_rows + list(skeptic_outcome.get("skeptic_telemetry") or []) if t]
    avg_tps = (sum(float(t.get("tokens_per_sec") or 0.0) for t in all_tels) / len(all_tels)) if all_tels else 0.0
    avg_ttft = (sum(float(t.get("ttft_ms") or 0.0) for t in all_tels) / len(all_tels)) if all_tels else 0.0
    sum_cost = sum(float(t.get("estimated_cost_usd") or 0.0) for t in all_tels)
    sum_savings = sum(float(t.get("estimated_savings_usd") or 0.0) for t in all_tels)
    agg_telemetry = {
        "provider": all_tels[-1].get("provider", provider_name) if all_tels else provider_name,
        "model": all_tels[-1].get("model", model_override or b_client.model) if all_tels else (model_override or b_client.model),
        "tokens_per_sec": round(avg_tps, 2),
        "ttft_ms": round(avg_ttft, 2),
        "generation_time_ms": round(sum(float(t.get("generation_time_ms") or 0.0) for t in all_tels), 2),
        "estimated_cost_usd": round(sum_cost, 6),
        "estimated_savings_usd": round(sum_savings, 6),
        "prompt_tokens": sum(int(t.get("prompt_tokens") or 0) for t in all_tels),
        "cached_tokens": sum(int(t.get("cached_tokens") or 0) for t in all_tels),
        "completion_tokens": sum(int(t.get("completion_tokens") or 0) for t in all_tels),
    }

    # Credit Failure Museum prevention if clean
    mistakes_prevented = 0
    if lessons and skeptic_outcome.get("verdict") == "VERIFIED":
        prev_res = mark_lessons_prevented(lessons, run_clean=True, db_path=db_path)
        mistakes_prevented = int(prev_res.get("prevented_count") or 0)

    artifact_files = [str(d.get("path")) for d in (gt.get("disk_hashes") or []) if d.get("exists") and d.get("path")]

    # Step E: Signed EVIDENCE.md + Shareable Proof Card
    ev_path, proof_card = _emit_evidence_and_proof_card(
        run_id=run_id,
        task_title=schedule["name"],
        workspace=ws,
        builder_res=builder_res,
        skeptic_res=skeptic_outcome,
        artifact_files=artifact_files,
        telemetry=agg_telemetry,
        mistakes_prevented=mistakes_prevented,
        rbac_leaks_blocked=int(ctx["rbac_leaks_blocked"]),
        test_runs=list(gt.get("test_runs") or []),
        is_mock=mock_run,
    )

    # Step F: 1-tap Approval creation (if needed) + Telegram notification + state.db persist
    proposed = builder_res.get("proposed_changes") or []
    approval_id = ""
    telegram_status = "not_requested"
    if schedule["require_approval"] and proposed:
        approval_id = f"nxap_{uuid.uuid4().hex[:12]}"
        conn = open_state_db(db_path)
        try:
            ensure_nexus_scheduler_tables(conn)
            conn.execute(
                """
                INSERT INTO nexus_approvals (id, run_id, schedule_id, action_summary, proposed_changes_json, status, callback_token, created_at)
                VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    approval_id, run_id, schedule["id"],
                    f"Apply {len(proposed)} proposed change(s) from '{schedule['name']}'",
                    json.dumps(proposed, default=str)[:4000],
                    uuid.uuid4().hex[:16],
                    _utc_now(),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    if allow_telegram and schedule["notify_telegram"]:
        if approval_id:
            msg_text = (
                f"[INDRA 1-TAP APPROVAL REQUIRED]\n"
                f"Task: {schedule['name']}\n"
                f"Verdict: {proof_card['verdict']} ({proof_card['confidence']})\n"
                f"Proposed Changes: {len(proposed)}\n"
                f"Receipt SHA-256: {proof_card['sha256_receipt'][:24]}...\n"
                f"Approval ID: {approval_id}"
            )
            markup = {
                "inline_keyboard": [[
                    {"text": "Approve Change", "callback_data": f"nx_approve:{approval_id}"},
                    {"text": "Reject", "callback_data": f"nx_reject:{approval_id}"},
                ]]
            }
            tg_res = send_telegram_notification(msg_text, reply_markup=markup, http_transport=telegram_transport)
        else:
            tg_res = send_telegram_notification(proof_card["markdown"], http_transport=telegram_transport)
        telegram_status = str(tg_res.get("status") or "unknown")

    now = _utc_now()
    next_run = validate_cron_expression(schedule["cron_expr"])
    final_status = "completed" if proof_card["verdict"] == "VERIFIED" else "abstained"
    conn = open_state_db(db_path)
    try:
        ensure_nexus_scheduler_tables(conn)
        conn.execute(
            """
            INSERT INTO nexus_runs (
                run_id, schedule_id, task_title, status, verdict, confidence,
                tokens_per_sec, ttft_ms, cost_usd, savings_usd,
                mistakes_prevented, rbac_leaks_blocked, evidence_path,
                sha256_receipt, proof_card_json, telegram_status, approval_id, is_mock, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id, schedule["id"], schedule["name"], final_status,
                proof_card["verdict"], proof_card["confidence"],
                proof_card["tokens_per_sec"], proof_card["ttft_ms"],
                proof_card["cost_usd"], proof_card["savings_usd"],
                mistakes_prevented, int(ctx["rbac_leaks_blocked"]),
                str(ev_path), proof_card["sha256_receipt"],
                json.dumps(proof_card), telegram_status, approval_id, 1 if mock_run else 0, now,
            ),
        )
        conn.execute(
            """
            UPDATE nexus_schedules
            SET last_run_at = ?, last_run_id = ?, last_status = ?, next_run_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (now, run_id, final_status, next_run, now, schedule["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "run_id": run_id,
        "schedule_id": schedule["id"],
        "status": final_status,
        "verdict": proof_card["verdict"],
        "confidence": proof_card["confidence"],
        "attempts": skeptic_outcome.get("attempts", 1),
        "fix_loop_used": bool(skeptic_outcome.get("fix_loop_used")),
        "auto_fix_resolved": bool(skeptic_outcome.get("auto_fix_resolved")),
        "rbac_leaks_blocked": int(ctx["rbac_leaks_blocked"]),
        "lessons_recalled": len(lessons),
        "mistakes_prevented": mistakes_prevented,
        "evidence_path": str(ev_path),
        "approval_id": approval_id,
        "telegram_status": telegram_status,
        "proof_card": proof_card,
    }


def collect_live_evidence_and_sessions(db_path: str | Path | None = None) -> dict[str, Any]:
    """Read real live session usage from state.db and edited-file receipts from verification_evidence.db."""
    from .fireworks_nexus import resolve_state_db_path

    state_db = resolve_state_db_path(db_path)
    summary: dict[str, Any] = {
        "total_sessions_with_tools": 0,
        "total_api_calls": 0,
        "total_tool_calls": 0,
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "total_cache_read_tokens": 0,
        "cache_hit_ratio": 0.0,
        "active_models": [],
        "recent_sessions": [],
    }
    evidence_records: list[dict[str, Any]] = []

    if state_db.is_file():
        conn = open_state_db(state_db)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "sessions" in tables:
                agg = conn.execute(
                    """
                    SELECT
                        COUNT(*) AS sessions_with_tools,
                        COALESCE(SUM(api_call_count), 0) AS api_calls,
                        COALESCE(SUM(tool_call_count), 0) AS tool_calls,
                        COALESCE(SUM(input_tokens), 0) AS input_tokens,
                        COALESCE(SUM(output_tokens), 0) AS output_tokens,
                        COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens
                    FROM sessions
                    WHERE COALESCE(tool_call_count, 0) > 0 OR COALESCE(api_call_count, 0) > 0
                    """
                ).fetchone()
                inp = int(agg["input_tokens"] or 0)
                cached = int(agg["cache_read_tokens"] or 0)
                denom = inp + cached
                summary["total_sessions_with_tools"] = int(agg["sessions_with_tools"] or 0)
                summary["total_api_calls"] = int(agg["api_calls"] or 0)
                summary["total_tool_calls"] = int(agg["tool_calls"] or 0)
                summary["total_input_tokens"] = inp
                summary["total_output_tokens"] = int(agg["output_tokens"] or 0)
                summary["total_cache_read_tokens"] = cached
                summary["cache_hit_ratio"] = round((cached / denom), 4) if denom > 0 else 0.0
                rows = conn.execute(
                    """
                    SELECT id, model, source, billing_provider, tool_call_count, api_call_count,
                           input_tokens, output_tokens, cache_read_tokens, started_at
                    FROM sessions
                    WHERE COALESCE(tool_call_count, 0) > 0 OR COALESCE(api_call_count, 0) > 0
                    ORDER BY started_at DESC
                    LIMIT 8
                    """
                ).fetchall()
                summary["recent_sessions"] = [dict(r) for r in rows]
                models = conn.execute(
                    """
                    SELECT DISTINCT model FROM sessions
                    WHERE model IS NOT NULL AND model != ''
                    ORDER BY started_at DESC
                    LIMIT 6
                    """
                ).fetchall()
                summary["active_models"] = [str(r[0]) for r in models]
        finally:
            conn.close()

    ve_path = state_db.parent / "verification_evidence.db"
    if ve_path.is_file():
        conn = sqlite3.connect(str(ve_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            vtables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "verification_state" in vtables:
                rows = conn.execute(
                    "SELECT session_id, root, last_edit_at, changed_paths_json FROM verification_state ORDER BY last_edit_at DESC LIMIT 12"
                ).fetchall()
                for row in rows:
                    try:
                        paths = json.loads(row["changed_paths_json"] or "[]")
                        if not isinstance(paths, list):
                            paths = []
                    except ValueError:
                        paths = []
                    clean_paths = [str(p) for p in paths if p]
                    existing = 0
                    for p_str in clean_paths:
                        with suppress(OSError):
                            if Path(p_str).is_file():
                                existing += 1
                    digest_src = json.dumps(
                        {"session_id": row["session_id"], "last_edit_at": row["last_edit_at"], "paths": clean_paths},
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                    evidence_records.append({
                        "session_id": str(row["session_id"] or ""),
                        "root": str(row["root"] or ""),
                        "last_edit_at": str(row["last_edit_at"] or ""),
                        "changed_paths": clean_paths[:12],
                        "changed_count": len(clean_paths),
                        "exists_on_disk": existing,
                        "sha256_receipt": hashlib.sha256(digest_src).hexdigest(),
                    })
        finally:
            conn.close()

    return {"live_sessions_summary": summary, "evidence_records": evidence_records}


def get_nexus_telemetry_dashboard(db_path: str | Path | None = None) -> dict[str, Any]:
    """Combine live (non-mock) nexus_telemetry, nexus_runs, failure_museum, and live session evidence."""
    _ensure_repo_app_on_path()
    from .auto_evidence import compute_harness_level_score
    from .fireworks_nexus import describe_nexus_config, summarize_nexus_telemetry

    tel = summarize_nexus_telemetry(db_path=db_path, limit=25, include_mock=False)
    conn = open_state_db(db_path)
    try:
        ensure_nexus_scheduler_tables(conn)
        ensure_failure_museum_table(conn)
        tel_status = conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN status = 'ok' THEN 1 ELSE 0 END), 0) AS ok_calls,
                COALESCE(SUM(CASE WHEN status != 'ok' THEN 1 ELSE 0 END), 0) AS error_calls
            FROM nexus_telemetry
            WHERE COALESCE(is_mock, 0) = 0
            """
        ).fetchone()
        run_agg = conn.execute(
            """
            SELECT
                COUNT(*) AS total_runs,
                COALESCE(SUM(CASE WHEN verdict = 'VERIFIED' THEN 1 ELSE 0 END), 0) AS verified_runs,
                COALESCE(SUM(rbac_leaks_blocked), 0) AS total_rbac_blocks,
                COALESCE(SUM(cost_usd), 0.0) AS run_cost,
                COALESCE(SUM(savings_usd), 0.0) AS run_savings,
                COALESCE(AVG(CASE WHEN tokens_per_sec > 0 THEN tokens_per_sec END), 0.0) AS run_avg_tps
            FROM nexus_runs
            WHERE COALESCE(is_mock, 0) = 0
            """
        ).fetchone()
        mock_run_agg = conn.execute(
            "SELECT COUNT(*) AS mock_runs, COALESCE(SUM(rbac_leaks_blocked), 0) AS mock_rbac FROM nexus_runs WHERE COALESCE(is_mock, 0) = 1"
        ).fetchone()
        fm_agg = conn.execute(
            """
            SELECT
                COUNT(*) AS total_lessons,
                COALESCE(SUM(CASE WHEN category = 'skeptic_catch' THEN times_seen ELSE 0 END), 0) AS skeptic_catches,
                COALESCE(SUM(times_prevented), 0) AS preventions,
                COALESCE(SUM(estimated_seconds_saved), 0) AS secs_saved
            FROM failure_museum
            """
        ).fetchone()
    finally:
        conn.close()

    live_ctx = collect_live_evidence_and_sessions(db_path=db_path)
    avg_tps = float(tel.get("avg_tokens_per_sec") or 0.0) or float(run_agg["run_avg_tps"] or 0.0)
    total_cost = float(tel.get("total_cost_usd") or 0.0) or float(run_agg["run_cost"] or 0.0)
    total_savings = float(tel.get("total_savings_usd") or 0.0) or float(run_agg["run_savings"] or 0.0)
    secs_saved = int(fm_agg["secs_saved"] or 0)
    preventions = int(fm_agg["preventions"] or 0)
    skeptic_catches = int(fm_agg["skeptic_catches"] or 0)
    rbac_blocks = int(run_agg["total_rbac_blocks"] or 0)
    verified_runs = int(run_agg["verified_runs"] or 0)
    total_runs = int(run_agg["total_runs"] or 0)

    harness = compute_harness_level_score(
        verified_runs=verified_runs,
        total_runs=total_runs,
        mistakes_prevented=preventions,
        rbac_blocks=rbac_blocks,
        avg_tokens_per_sec=avg_tps,
        skeptic_catches=skeptic_catches,
    )
    return {
        "avg_tokens_per_sec": round(avg_tps, 2),
        "avg_ttft_ms": float(tel.get("avg_ttft_ms") or 0.0),
        "total_calls": int(tel.get("calls") or 0),
        "ok_calls": int((tel_status["ok_calls"] if tel_status else 0) or 0),
        "error_calls": int((tel_status["error_calls"] if tel_status else 0) or 0),
        "mock_calls": int(tel.get("mock_calls") or 0),
        "mock_runs": int((mock_run_agg["mock_runs"] if mock_run_agg else 0) or 0),
        "total_cost_usd": round(total_cost, 6),
        "total_savings_usd": round(total_savings, 6),
        "hours_saved": round(secs_saved / 3600.0, 2),
        "seconds_saved": secs_saved,
        "skeptic_catches": skeptic_catches,
        "failure_museum_lessons": int(fm_agg["total_lessons"] or 0),
        "failure_museum_preventions": preventions,
        "rbac_blocks": rbac_blocks,
        "verified_runs": verified_runs,
        "total_runs": total_runs,
        "harness_level": harness,
        "cache_hit_ratio": tel.get("cache_hit_ratio", 0.0),
        "last_model": tel.get("last_model"),
        "last_provider": tel.get("last_provider"),
        "recent_telemetry": tel.get("recent") or [],
        "live_sessions_summary": live_ctx["live_sessions_summary"],
        "evidence_records": live_ctx["evidence_records"],
        "config_summary": describe_nexus_config(),
    }
