"""Dual-Brain Independent Skeptic Verifier (Phase 5, Component 3).

Never lets a Builder agent grade its own homework. Inspects ONLY:
(a) the user's goal, and
(b) hard ground-truth evidence: executed tool outputs, test exit codes, and
    disk SHA-256 hashes (explicitly ignoring Builder's unverified prose).

Enforces strict structured JSON verdicts (VERIFIED | NEEDS_FIX | ABSTAIN),
caps auto-fix retries to at most 1 loop, logs catches to the Failure Museum,
and fails closed with ABSTAIN when proof remains incomplete.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Callable

from .failure_museum import record_failure_event
from .fireworks_nexus import FireworksNexusClient


VALID_VERDICTS = {"VERIFIED", "NEEDS_FIX", "ABSTAIN"}
VALID_CONFIDENCE = {"HIGH", "MEDIUM", "LOW"}

SKEPTIC_SYSTEM_PROMPT = (
    "You are Indra Independent Skeptic Verifier. Never trust Builder prose or self-claims. "
    "Examine ONLY the user goal plus measured tool traces, command/test exit codes, and SHA-256 disk hashes. "
    "Respond ONLY with valid JSON matching exactly: "
    '{"verdict":"VERIFIED|NEEDS_FIX|ABSTAIN","confidence":"HIGH|MEDIUM|LOW",'
    '"issues":["..."],"evidence_checked":["..."]}. '
    "Return NEEDS_FIX if tests failed, required files are missing, or tool errors occurred. "
    "Return ABSTAIN if evidence is insufficient to prove completion."
)


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = str(raw or "").strip()
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        return None


def _compact_result(res: Any, max_val: int = 360) -> dict[str, Any]:
    if not isinstance(res, dict):
        return {"output": str(res)[:max_val]}
    out: dict[str, Any] = {}
    for idx, (k, v) in enumerate(res.items()):
        if idx >= 12:
            break
        key = str(k)[:48]
        if isinstance(v, (bool, int, float)) or v is None:
            out[key] = v
        elif isinstance(v, list):
            out[key] = [str(item)[:120] for item in v[:10]]
        else:
            out[key] = str(v)[:max_val]
    return out


def sanitize_evidence_for_skeptic(ground_truth: dict[str, Any]) -> dict[str, Any]:
    """Strip unverified Builder prose fields; retain only measurable evidence."""
    tool_outputs = []
    for item in (ground_truth.get("tool_outputs") or [])[:40]:
        if not isinstance(item, dict):
            continue
        tool_outputs.append({
            "tool": str(item.get("tool") or "unknown")[:64],
            "category": str(item.get("category") or "ok")[:32],
            "duration_ms": float(item.get("duration_ms") or 0.0),
            "result": _compact_result(item.get("result")),
        })
    test_runs = []
    for t in (ground_truth.get("test_runs") or [])[:20]:
        if not isinstance(t, dict):
            continue
        raw_detail = t.get("detail") or t.get("stdout") or t.get("stderr") or ""
        test_runs.append({
            "name": str(t.get("name") or t.get("command") or "test")[:120],
            "exit_code": int(t.get("exit_code")) if t.get("exit_code") is not None else None,
            "passed": int(t.get("passed") or 0),
            "failed": int(t.get("failed") or 0),
            "detail": str(raw_detail)[:350],
        })
    disk_hashes = []
    for d in (ground_truth.get("disk_hashes") or [])[:40]:
        if not isinstance(d, dict):
            continue
        disk_hashes.append({
            "path": str(d.get("path") or "")[:240],
            "exists": bool(d.get("exists", False)),
            "bytes": int(d.get("bytes") or 0),
            "sha256": str(d.get("sha256") or "")[:64],
        })
    return {
        "tool_outputs": tool_outputs,
        "test_runs": test_runs,
        "disk_hashes": disk_hashes,
        "policy_blocks": list(ground_truth.get("policy_blocks") or [])[:10],
        "require_artifacts": bool(ground_truth.get("require_artifacts", False)),
    }


def _deterministic_audit(ev: dict[str, Any]) -> tuple[list[str], list[str], bool]:
    """Independent deterministic checks executed before accepting VERIFIED."""
    issues: list[str] = []
    checked: list[str] = []
    hard_fail = False

    test_runs = ev.get("test_runs") or []
    for t in test_runs:
        name = t.get("name", "test")
        code = t.get("exit_code")
        failed = int(t.get("failed") or 0)
        checked.append(f"test:{name}:exit={code}:failed={failed}")
        if code is not None and code != 0:
            issues.append(f"Test '{name}' exited with code {code}.")
            hard_fail = True
        if failed > 0:
            issues.append(f"Test '{name}' reported {failed} failed assertions.")
            hard_fail = True

    disk_hashes = ev.get("disk_hashes") or []
    for d in disk_hashes:
        p = d.get("path", "")
        checked.append(f"sha256:{p}:{d.get('sha256', '')[:16]}")
        if not d.get("exists") or not d.get("sha256"):
            issues.append(f"Expected artifact '{p}' is missing or unhashed on disk.")
            hard_fail = True

    tool_outputs = ev.get("tool_outputs") or []
    for row in tool_outputs:
        tool_name = row.get("tool", "unknown")
        cat = row.get("category", "ok")
        checked.append(f"tool:{tool_name}:{cat}")
        if cat in {"tool_error", "invalid_tool_call", "circuit_open", "tool_timeout", "tool_exception", "permission_denied"}:
            err_msg = ""
            res = row.get("result")
            if isinstance(res, dict):
                err_msg = str(res.get("error") or "")[:180]
            issues.append(f"Tool '{tool_name}' failed ({cat}): {err_msg or 'check trace'}.")
            hard_fail = True

    if not test_runs and not disk_hashes and not tool_outputs:
        issues.append("No tool traces, test exit codes, or disk hashes provided.")
        hard_fail = True

    return issues, checked, hard_fail


def normalize_skeptic_verdict(
    raw_text: str,
    evidence: dict[str, Any],
) -> dict[str, Any]:
    """Validate Skeptic JSON strictly and apply fail-closed evidence guards + deterministic pre-check."""
    det_issues, det_checked, hard_fail = _deterministic_audit(evidence)
    has_passing_tests = bool(evidence.get("test_runs")) and not any(
        (t.get("exit_code") is not None and int(t.get("exit_code")) != 0) or int(t.get("failed") or 0) > 0
        for t in (evidence.get("test_runs") or [])
    )
    has_hashed_disks = bool(evidence.get("disk_hashes")) and all(
        d.get("exists") and d.get("sha256") for d in (evidence.get("disk_hashes") or [])
    )
    det_clean_pass = (not hard_fail) and (has_passing_tests or has_hashed_disks)

    parsed = _extract_json_object(raw_text)
    if parsed is None:
        if det_clean_pass:
            return {
                "verdict": "VERIFIED",
                "confidence": "HIGH" if has_passing_tests else "MEDIUM",
                "issues": [],
                "evidence_checked": det_checked + ["deterministic_precheck:passed"],
            }
        return {
            "verdict": "ABSTAIN",
            "confidence": "LOW",
            "issues": det_issues or ["Skeptic returned invalid JSON; fail-closed abstain."],
            "evidence_checked": det_checked,
        }

    verdict = str(parsed.get("verdict") or "ABSTAIN").strip().upper()
    if verdict not in VALID_VERDICTS:
        verdict = "ABSTAIN"
    confidence = str(parsed.get("confidence") or "LOW").strip().upper()
    if confidence not in VALID_CONFIDENCE:
        confidence = "LOW"

    raw_issues = parsed.get("issues") if isinstance(parsed.get("issues"), list) else []
    llm_issues = [str(x).strip()[:280] for x in raw_issues if str(x).strip()]
    raw_ev = parsed.get("evidence_checked") if isinstance(parsed.get("evidence_checked"), list) else []
    llm_ev = [str(x).strip()[:160] for x in raw_ev if str(x).strip()]

    merged_issues = list(dict.fromkeys(det_issues + llm_issues))
    merged_checked = list(dict.fromkeys(det_checked + llm_ev))

    # Never let LLM claim VERIFIED when deterministic ground-truth checks failed.
    if hard_fail and verdict == "VERIFIED":
        verdict = "NEEDS_FIX" if (det_issues or llm_issues) else "ABSTAIN"
        if confidence == "HIGH":
            confidence = "MEDIUM"
    # When deterministic tests/disk hashes pass cleanly with zero issues, do not downgrade to false ABSTAIN.
    elif verdict == "ABSTAIN" and det_clean_pass and not llm_issues:
        verdict = "VERIFIED"
        confidence = "HIGH" if has_passing_tests else "MEDIUM"
        merged_checked = list(dict.fromkeys(merged_checked + ["deterministic_precheck:passed"]))
    if verdict == "NEEDS_FIX" and not merged_issues:
        merged_issues.append("Skeptic requested verification fix.")

    return {
        "verdict": verdict,
        "confidence": confidence,
        "issues": merged_issues if verdict != "VERIFIED" else llm_issues,
        "evidence_checked": merged_checked,
    }


class SkepticVerifier:
    """Independent Skeptic pass using a configurable fast non-thinking Nexus client/model."""

    def __init__(
        self,
        client: FireworksNexusClient | None = None,
        *,
        db_path: str | Path | None = None,
        model_override: str | None = None,
        provider: str | None = None,
        supports_reasoning: bool = False,
        is_mock: bool = False,
    ) -> None:
        if client is not None:
            self.client = client
        else:
            prov = provider or os.getenv("INDRA_SKEPTIC_PROVIDER") or os.getenv("INDRA_NEXUS_PROVIDER") or "fireworks"
            mod = model_override or os.getenv("FIREWORKS_SKEPTIC_MODEL") or os.getenv("INDRA_SKEPTIC_MODEL")
            self.client = FireworksNexusClient(
                provider=prov,
                model=mod,
                db_path=db_path,
                supports_reasoning=supports_reasoning,
                nexus_mode="open_weight",
                is_mock=is_mock,
            )
        self.db_path = db_path

    def verify(
        self,
        *,
        goal: str,
        ground_truth: dict[str, Any],
        run_id: str = "",
        session_id: str = "",
        log_catch: bool = True,
    ) -> dict[str, Any]:
        """Run deterministic pre-check first; skip LLM when local tests already failed non-zero."""
        sanitized = sanitize_evidence_for_skeptic(ground_truth)
        det_issues, det_checked, hard_fail = _deterministic_audit(sanitized)
        failed_local_test = any(
            (t.get("exit_code") is not None and int(t.get("exit_code")) != 0) or int(t.get("failed") or 0) > 0
            for t in (sanitized.get("test_runs") or [])
        )
        if failed_local_test:
            verdict: dict[str, Any] = {
                "verdict": "NEEDS_FIX",
                "confidence": "HIGH",
                "issues": det_issues or ["Deterministic test run exited non-zero."],
                "evidence_checked": det_checked,
                "llm_skipped": True,
                "telemetry": {},
            }
            if log_catch:
                issue_text = "; ".join(verdict["issues"][:3]) or "Deterministic test failure."
                verdict["lesson_captured"] = record_failure_event(
                    signature="skeptic_catch:needs_fix",
                    category="skeptic_catch",
                    root_cause=issue_text[:400],
                    fix_rule="Verify failing test assertions locally before claiming completion.",
                    keywords=str(goal or "")[:200],
                    db_path=self.db_path,
                )
            return verdict

        user_payload = json.dumps(
            {
                "goal": str(goal or "")[:1200],
                "ground_truth_evidence": sanitized,
                "deterministic_precheck": {"hard_fail": hard_fail, "checked": det_checked[:12]},
                "note": "Builder prose is omitted intentionally. Verify only the evidence above.",
            },
            indent=2,
            default=str,
        )
        messages = [
            {"role": "system", "content": SKEPTIC_SYSTEM_PROMPT},
            {"role": "user", "content": user_payload},
        ]
        max_toks = max(512, min(8192, int(os.getenv("INDRA_SKEPTIC_MAX_TOKENS", "4096"))))
        res = self.client.chat_completion(
            messages,
            temperature=0.0,
            max_tokens=max_toks,
            run_id=run_id,
            session_id=session_id,
            stream=False,
            response_format={"type": "json_object"},
        )
        raw_content = str((res.get("message") or {}).get("content") or "")
        verdict = normalize_skeptic_verdict(raw_content, sanitized)
        verdict["llm_skipped"] = False
        verdict["telemetry"] = res.get("telemetry") or {}
        if log_catch and verdict["verdict"] in {"NEEDS_FIX", "ABSTAIN"}:
            issue_text = "; ".join(verdict["issues"][:3]) or "Verification evidence incomplete."
            verdict["lesson_captured"] = record_failure_event(
                signature=f"skeptic_catch:{verdict['verdict'].lower()}",
                category="skeptic_catch",
                root_cause=issue_text[:400],
                fix_rule="Ensure passing tests, error-free tool runs, and hashed workspace outputs before finishing.",
                keywords=str(goal or "")[:200],
                db_path=self.db_path,
            )
        return verdict


def run_builder_with_skeptic(
    *,
    goal: str,
    builder_fn: Callable[[str, list[str] | None], dict[str, Any]],
    skeptic: SkepticVerifier,
    run_id: str = "",
    session_id: str = "",
) -> dict[str, Any]:
    """Execute Builder -> Skeptic -> at most 1 bounded auto-fix loop -> final Verdict.

    builder_fn(goal, fix_issues) must return a dict containing:
      - answer: str (NEVER sent to Skeptic)
      - ground_truth: dict (tool_outputs, test_runs, disk_hashes, policy_blocks)
    """
    build1 = builder_fn(goal, None)
    gt1 = build1.get("ground_truth") if isinstance(build1.get("ground_truth"), dict) else {}
    v1 = skeptic.verify(goal=goal, ground_truth=gt1, run_id=run_id, session_id=session_id, log_catch=True)

    telemetry_runs = [v1.get("telemetry") or {}]
    if v1["verdict"] == "VERIFIED":
        return {
            **v1,
            "attempts": 1,
            "fix_loop_used": False,
            "auto_fix_resolved": False,
            "builder_result": build1,
            "skeptic_telemetry": telemetry_runs,
        }

    if v1["verdict"] == "ABSTAIN":
        return {
            **v1,
            "attempts": 1,
            "fix_loop_used": False,
            "auto_fix_resolved": False,
            "builder_result": build1,
            "skeptic_telemetry": telemetry_runs,
        }

    # Verdict == NEEDS_FIX: strictly 1 bounded auto-fix loop with exact issue diagnostics.
    build2 = builder_fn(goal, list(v1.get("issues") or []))
    gt2 = build2.get("ground_truth") if isinstance(build2.get("ground_truth"), dict) else {}
    v2 = skeptic.verify(goal=goal, ground_truth=gt2, run_id=run_id, session_id=session_id, log_catch=True)
    telemetry_runs.append(v2.get("telemetry") or {})

    if v2["verdict"] == "NEEDS_FIX":
        # Bounded retry exhausted: degrade honestly to ABSTAIN instead of faking done.
        v2 = {
            **v2,
            "verdict": "ABSTAIN",
            "confidence": "LOW",
            "issues": list(dict.fromkeys((v2.get("issues") or []) + ["Max 1 auto-fix attempt exhausted; returning honest ABSTAIN with missing proof."])),
        }

    return {
        **v2,
        "attempts": 2,
        "fix_loop_used": True,
        "auto_fix_resolved": v2["verdict"] == "VERIFIED",
        "initial_verdict": v1["verdict"],
        "initial_issues": v1.get("issues") or [],
        "builder_result": build2,
        "skeptic_telemetry": telemetry_runs,
    }
