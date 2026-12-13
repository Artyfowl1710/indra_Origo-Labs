"""Guarded Self-Optimizing Environment (Phase 2). Propose-only by default."""
from .telemetry import scan_state_db, rank_findings
from .propose import propose_from_findings, render_proposal_md
from .bench import evaluate
from .gate import apply_proposal, rollback, snapshot_files, mode

__all__ = ["scan_state_db", "rank_findings", "propose_from_findings", "render_proposal_md", "evaluate", "apply_proposal", "rollback", "snapshot_files", "mode"]
