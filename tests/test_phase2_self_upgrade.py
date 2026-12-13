import json, os, sqlite3, tempfile, unittest
from pathlib import Path
import sys
from unittest.mock import patch

HERMES_AGENT_ROOT = Path(__file__).resolve().parents[1] / "indra" / "SIH-26" / "hermes-agent"
sys.path.insert(0, str(HERMES_AGENT_ROOT))
try:
    from agent.self_upgrade import (
        apply_proposal, evaluate, propose_from_findings, rank_findings,
        rollback, scan_state_db, snapshot_files,
    )
finally:
    sys.path.remove(str(HERMES_AGENT_ROOT))


def make_db(path: Path) -> None:
    conn = sqlite3.connect(str(path))
    try:
        _make_db_body(conn)
    finally:
        conn.close()

def _make_db_body(conn) -> None:
    conn.execute("CREATE TABLE sessions (id TEXT, model TEXT, tool_call_count INT, message_count INT)")
    conn.execute("CREATE TABLE messages (id INT, session_id TEXT, role TEXT, content TEXT, tool_calls TEXT)")
    conn.execute("CREATE TABLE session_model_usage (session_id TEXT, model TEXT, input_tokens INT, output_tokens INT, estimated_cost_usd REAL, api_call_count INT)")
    conn.execute("INSERT INTO sessions VALUES ('s1','m-local',42,80),('s2','m-cloud',3,6)")
    calls = json.dumps([{"function": {"name": "read_file"}}])
    conn.execute("INSERT INTO messages (id,session_id,role,content,tool_calls) VALUES (1,'s1','assistant','',?)", (calls,))
    conn.execute("INSERT INTO messages (id,session_id,role,content,tool_calls) VALUES (2,'s1','tool',?,NULL)", (json.dumps({"error": "boom"}),))
    conn.execute("INSERT INTO messages (id,session_id,role,content,tool_calls) VALUES (3,'s2','tool',?,NULL)", (json.dumps({"error": "circuit_open x"}),))
    conn.execute("INSERT INTO session_model_usage VALUES ('s2','m-cloud',10000,2000,1.5,10)")
    conn.commit()


class TelemetryTests(unittest.TestCase):
    def test_scan_counts_and_ranks(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "state.db"; make_db(db)
            report = scan_state_db(db)
            self.assertEqual(report["session_count"], 2)
            self.assertEqual(report["message_count"], 3)
            self.assertEqual(report["failure_signals"]["tool_error_messages"], 2)
            findings = rank_findings(report)
            ids = [f["id"] for f in findings]
            self.assertIn("heavy_sessions", ids)
            self.assertIn("tool_errors", ids)
            self.assertIn("cloud_cost", ids)

    def test_scan_missing_tables_degrades(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "empty.db"; sqlite3.connect(str(db)).close()
            report = scan_state_db(db)
            self.assertEqual(report["tables_present"], [])


class ProposalTests(unittest.TestCase):
    def test_tool_errors_produce_core_patch_proposal_propose_only(self):
        p = propose_from_findings([{"id": "tool_errors", "severity": "high", "title": "many errors", "evidence": {"n": 9}, "why": "w"}])
        self.assertEqual(p["mode"], "propose_only")
        self.assertTrue(p["requires_approval"])
        self.assertEqual(p["kind"], "core_patch")

    def test_empty_findings_give_none(self):
        self.assertEqual(propose_from_findings([])["kind"], "none")


class BenchTests(unittest.TestCase):
    def test_gain_plus_10pct_no_regression_keeps(self):
        r = evaluate({"latency_ms": 1000, "pass_score": 90}, {"latency_ms": 850, "pass_score": 90.5})
        self.assertTrue(r["keep"]); self.assertIn("latency_ms", r["gains"])

    def test_regression_over_5pct_rejects_even_with_gain(self):
        r = evaluate({"latency_ms": 1000, "pass_score": 90}, {"latency_ms": 800, "pass_score": 80})
        self.assertFalse(r["keep"]); self.assertIn("pass_score", r["regressions"])

    def test_small_gain_no_regression_rejects(self):
        r = evaluate({"latency_ms": 1000}, {"latency_ms": 980})
        self.assertFalse(r["keep"])


class GateTests(unittest.TestCase):
    def test_propose_mode_refuses_apply_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); (root / "f.txt").write_text("orig")
            prop = {"proposal_id": "abc123"}
            with patch.dict(os.environ, {"INDRA_SELF_UPGRADE_MODE": "propose"}):
                r = apply_proposal(prop, {"f.txt": "new"}, root, root / "snap",
                                     approval={"approver": "mihir", "proposal_id": "abc123"})
            self.assertFalse(r["applied"]); self.assertEqual((root / "f.txt").read_text(), "orig")

    def test_apply_requires_matching_approval_then_rollback_restores(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); (root / "f.txt").write_text("orig")
            prop = {"proposal_id": "abc123"}
            with patch.dict(os.environ, {"INDRA_SELF_UPGRADE_MODE": "apply"}):
                bad = apply_proposal(prop, {"f.txt": "bad"}, root, root / "snap",
                                       approval={"approver": "mihir", "proposal_id": "WRONG"})
                self.assertFalse(bad["applied"])
                ok = apply_proposal(prop, {"f.txt": "new"}, root, root / "snap",
                                      approval={"approver": "mihir", "proposal_id": "abc123"})
            self.assertTrue(ok["applied"]); self.assertEqual((root / "f.txt").read_text(), "new")
            restored = rollback(root / "snap", root)
            self.assertIn("f.txt", restored); self.assertEqual((root / "f.txt").read_text(), "orig")

    def test_snapshot_files_copies_existing_only(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); (root / "a.txt").write_text("A")
            snap = root / "snap"
            taken = snapshot_files(["a.txt", "missing.txt"], root, snap)
            self.assertEqual(taken, ["a.txt"]); self.assertEqual((snap / "a.txt").read_text(), "A")


if __name__ == "__main__":
    unittest.main()
