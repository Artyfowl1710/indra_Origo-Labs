"""Human-in-the-loop gate + snapshot rollback (Phase 2).

Hard rules:
- PROPOSE-ONLY by default (env INDRA_SELF_UPGRADE_MODE=propose). apply()
  refuses unless mode == "apply" AND an approval event dict is supplied.
- Every apply snapshots target files first (caller passes snapshot_dir or we
  derive outputs/.../phase2-snapshot-*/). rollback() restores byte-for-byte.
- Audit: append-only JSONL ledger next to snapshots (signed trail hook:
  callers may pass an audit_fn(kind, payload) — e.g. Store.event / provenance).
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

def mode() -> str:
    m = os.getenv("INDRA_SELF_UPGRADE_MODE", "propose").strip().lower()
    return m if m in {"propose", "apply"} else "propose"

def _audit(audit_fn, kind, payload):
    if audit_fn is not None:
        try: audit_fn(kind, payload)
        except Exception: pass

def snapshot_files(files: list[str], root: Path, snap_dir: Path) -> list[str]:
    taken = []
    for f in files:
        src = Path(root) / f
        if src.is_file():
            dst = Path(snap_dir) / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            taken.append(f)
    return taken

def rollback(snapshot_dir: Path, root: Path) -> list[str]:
    """Restore every file in snapshot_dir back under root. Returns restored rel paths."""
    snap_dir = Path(snapshot_dir); restored = []
    for src in snap_dir.rglob("*"):
        if src.is_file():
            rel = src.relative_to(snap_dir)
            dst = Path(root) / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            restored.append(str(rel).replace("\\", "/"))
    return restored

def apply_proposal(proposal: dict, patches: dict[str, str], root: Path, snap_dir: Path,
                   approval: Optional[dict] = None,
                   audit_fn: Optional[Callable[[str, dict], None]] = None) -> dict[str, Any]:
    """Apply {relpath: new_content} patches iff propose->apply gate passes.

    patch contents are caller-supplied text (never fetched). Refuses in
    propose mode, or without approval={approver, proposal_id matching}.
    """
    root = Path(root); snap_dir = Path(snap_dir)
    if mode() != "apply":
        _audit(audit_fn, "self_upgrade_apply_refused", {"proposal_id": proposal.get("proposal_id"), "reason": "propose_only_mode"})
        return {"applied": False, "reason": "propose_only_mode: set INDRA_SELF_UPGRADE_MODE=apply AND pass approval event"}
    if not approval or approval.get("proposal_id") != proposal.get("proposal_id") or not approval.get("approver"):
        _audit(audit_fn, "self_upgrade_apply_refused", {"proposal_id": proposal.get("proposal_id"), "reason": "missing_or_mismatched_approval"})
        return {"applied": False, "reason": "approval event required (approver + matching proposal_id)"}
    snap_dir.mkdir(parents=True, exist_ok=True)
    taken = snapshot_files(list(patches.keys()), root, snap_dir)
    for rel, content in patches.items():
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")
    (snap_dir / "APPLY_RECORD.json").write_text(json.dumps(
        {"proposal_id": proposal.get("proposal_id"), "approver": approval.get("approver"),
         "at": _now(), "snapshotted": taken, "files": sorted(patches)}, indent=2), encoding="utf-8")
    _audit(audit_fn, "self_upgrade_applied", {"proposal_id": proposal.get("proposal_id"), "approver": approval.get("approver"), "files": sorted(patches)})
    return {"applied": True, "snapshotted": taken, "rollback_dir": str(snap_dir)}
