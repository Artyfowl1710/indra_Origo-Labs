"""Self-upgrade proposals (Phase 2): friction -> ONE concrete, gated upgrade.

PROPOSE-ONLY by default. This module never writes to indra/ or config.yaml;
it emits a proposal dict + unified-diff preview that gate.py can apply only
after an explicit approval event. Kinds: skill | helper_script | routing_rule | core_patch.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

def _sluify(text: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in text.lower()).strip("-")[:48] or "friction"

def propose_from_findings(findings: list[dict], report: dict | None = None) -> dict[str, Any]:
    """Pick the highest-severity finding and emit one concrete proposal."""
    if not findings:
        return {"kind": "none", "title": "No friction found", "detail": "Telemetry clean; no proposal."}
    top = findings[0]
    fid = top.get("id", "friction")
    if fid == "tool_errors":
        kind = "core_patch"
        title = "Harden tool-error surfacing: breaker metrics + chunk hint already in P1 — add session-end friction digest"
        files = ["agent/tool_reliability.py", "model_tools.py"]
        detail = ("Extend Phase 1 breaker with per-session trip counters persisted to the run trace, "
                  "and auto-emit a friction digest in Auto-Evidence. Prevents silent retry storms across sessions.")
    elif fid == "heavy_sessions":
        kind = "routing_rule"
        title = "Route read-only subtasks in heavy sessions to local Ollama/Qwen workers"
        files = ["config.yaml (proposal only)"]
        detail = ("Sessions with >=20 tool calls fan out read-only work (read_file/search/list) to local "
                  "model; cloud model keeps synthesis. Expected: lower cost + latency on retrieval-heavy runs.")
    elif fid == "cloud_cost":
        kind = "routing_rule"
        title = "Pin short/read-only tasks to local model profile"
        files = ["config.yaml (proposal only)"]
        detail = "Use harness Fast profile + local provider for short tasks; reserve cloud for deep/build tasks."
    elif fid == "local_routing_candidates":
        kind = "skill"
        title = "Add local-readonly-worker skill for parallel retrieval"
        files = ["skills/software-development/local-readonly-worker/SKILL.md"]
        detail = "Reusable skill: delegate read_file/search/list subtasks to local model workers; verify via Auto-Evidence."
    else:
        kind = "helper_script"
        title = f"Helper script for {fid}"
        files = ["scripts/self_upgrade_helper.py"]
        detail = top.get("why", "")
    slug = _sluify(top.get("title", fid))
    pid = hashlib.sha256(f"{_now()}:{slug}:{fid}".encode()).hexdigest()[:12]
    return {
        "proposal_id": pid, "kind": kind, "title": title, "detail": detail,
        "target_files": files, "friction_id": fid, "severity": top.get("severity"),
        "evidence_summary": str(top.get("evidence", ""))[:600],
        "mode": "propose_only",
        "requires_approval": True,
        "rollback": "snapshot-before-apply (phase*-snapshot-*) + git/snapshot restore; see gate.rollback()",
        "created_at": _now(),
    }

def render_proposal_md(p: dict) -> str:
    return "\n".join([
        f"# Self-Upgrade Proposal `{p.get('proposal_id','?')}` ({p.get('kind')})",
        "", f"- Created: {p.get('created_at')}  ·  Mode: **{p.get('mode')}**  ·  Approval required: {p.get('requires_approval')}",
        f"- Friction: `{p.get('friction_id')}` (severity {p.get('severity')})",
        "", f"## {p.get('title')}", "", p.get("detail", ""),
        "", "## Target files (proposal only — nothing written yet)", "",
        *[f"- `{f}`" for f in p.get("target_files", [])],
        "", "## Evidence", "", str(p.get("evidence_summary", ""))[:1000],
        "", "## Rollback", "", p.get("rollback", ""),
        "", "_Gate: bench must show >=+10% improvement on >=1 metric and <=5% regression on all others (bench.py). No write happens without gate.approve()._",
    ])
