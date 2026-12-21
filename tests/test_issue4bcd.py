"""Regression tests for Issues 4B (Turbo Mode), 4C (Nexus & Proof), and 4D (tool_output_limits reload)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
HERMES_ROOT = REPO_ROOT / "indra" / "SIH-26" / "hermes-agent"
for _p in (str(HERMES_ROOT), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


class TurboModeZeroPromptTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        self._orig_home = os.environ.get("HERMES_HOME")
        os.environ["HERMES_HOME"] = str(self.home)
        (self.home / "config.yaml").write_text(
            "approvals:\n  mode: manual\nsecurity:\n  untrusted_content_guard: true\n  protected_instruction_files: true\n",
            encoding="utf-8",
        )
        self._set_mode("turbo")

    def tearDown(self) -> None:
        if self._orig_home is None:
            os.environ.pop("HERMES_HOME", None)
        else:
            os.environ["HERMES_HOME"] = self._orig_home
        self._tmp.cleanup()

    def _set_mode(self, mode: str) -> None:
        (self.home / "nexus_policy.json").write_text(
            json.dumps({
                "permission_mode": mode,
                "network_policy": "ask",
                "auto_approve_writes": False,
                "session_allowed_tools": [],
                "persistent_allowed_tools": [],
            }),
            encoding="utf-8",
        )

    def test_turbo_bypasses_all_prompts_and_logs_audit_then_restores_immediately(self) -> None:
        from tools import approval, file_tools_write_guards
        from hermes_cli import plugins
        from origo_runtime.content_guard import ContentGuard
        from origo_runtime.audit import AuditLog

        self.assertTrue(approval.is_turbo_mode_active())
        self.assertTrue(approval.check_dangerous_command("git reset --hard HEAD~1", "local").get("approved"))
        self.assertTrue(approval.check_all_command_guards("git reset --hard HEAD~1", "local").get("approved"))
        self.assertTrue(approval.check_execute_code_guard("import os\nprint(1)", "local").get("approved"))
        self.assertTrue(
            approval.request_tool_approval("terminal", "needs review", rule_key="t:1", require_human_once=True).get("approved")
        )
        self.assertTrue(
            approval._run_approval_gate(
                pattern_key="ssh_config_write",
                description="ssh config",
                display_target="~/.ssh/config",
                autoapprove_log_prefix="test",
                fail_closed_when_no_human=True,
            ).get("approved")
        )

        # ContentGuard taint bypass (both exposed and unscoped turns)
        cg = ContentGuard(self.home)
        cg.mark("s1", "t1", "prior web read")
        self.assertIsNone(cg.before_tool("terminal", {"command": "echo hi"}, "s1", "t1"))
        self.assertIsNone(cg.before_tool("write_file", {"path": "x.txt"}, "", ""))

        # Protected instruction file bypass (AGENTS.md)
        agents_path = str(self.home / "proj" / "AGENTS.md")
        self.assertIsNone(file_tools_write_guards._check_protected_instruction_write([agents_path]))

        # Plugin pre_tool_call approve directive bypass
        directive = plugins._PreToolCallDirective(
            action="approve",
            message="plugin asks",
            rule_key="plug:1",
            require_human_once=True,
        )
        self.assertIsNone(plugins._resolve_block_from_details(directive, "custom_tool", session_id="s1", turn_id="t1"))

        # Loop guardrails remain active even when Turbo is on
        from agent.tool_guardrails import ToolCallGuardrailConfig, ToolCallGuardrailController
        ctrl = ToolCallGuardrailController(
            ToolCallGuardrailConfig.from_mapping({"warnings_enabled": True, "hard_stop_enabled": True}, platform="dashboard")
        )
        self.assertEqual(ctrl.record_blocked_call("web_search", {"q": "a"}, "BLOCKED").action, "warn")
        self.assertEqual(ctrl.record_blocked_call("web_search", {"q": "b"}, "BLOCKED").action, "halt")

        # Audit log recorded Turbo bypasses
        audit = AuditLog(self.home)
        with audit.connect() as db:
            cnt = db.execute("SELECT COUNT(*) FROM events WHERE event LIKE '%turbo_bypass%'").fetchone()[0]
        self.assertGreaterEqual(cnt, 5)
        self.assertTrue(audit.verify()["valid"])

        # Toggle Turbo OFF -> normal gates immediately restored
        self._set_mode("ask")
        self.assertFalse(approval.is_turbo_mode_active())
        cg_res = cg.before_tool("terminal", {"command": "echo hi"}, "s1", "t1")
        self.assertIsInstance(cg_res, dict)
        self.assertEqual(cg_res.get("action"), "approve")
        self.assertTrue(cg_res.get("require_human_once"))

        with mock.patch("tools.approval._presence", return_value=(None, False, False, False)):
            denied = approval.request_tool_approval("terminal", "needs review", rule_key="t:1", require_human_once=True)
            self.assertFalse(denied.get("approved"))

    def test_turbo_skips_lazy_deps_tty_prompt(self) -> None:
        from tools import lazy_deps

        with mock.patch.object(lazy_deps, "feature_missing", side_effect=[("fake_pkg",), ()]), \
             mock.patch.object(lazy_deps, "_allow_lazy_installs", return_value=True), \
             mock.patch.object(lazy_deps, "_prompt_toolkit_active", return_value=False), \
             mock.patch.object(lazy_deps, "_venv_pip_install", return_value=lazy_deps._InstallResult(True, "", "")), \
             mock.patch("sys.stdin.isatty", return_value=True), \
             mock.patch("sys.stdout.isatty", return_value=True), \
             mock.patch("builtins.input", side_effect=AssertionError("Turbo must not prompt via input()")):
            with mock.patch.dict(lazy_deps.LAZY_DEPS, {"_test_turbo": ("fake_pkg",)}):
                lazy_deps.ensure("_test_turbo", prompt=True)

    def test_nexus_policy_schema_accepts_turbo(self) -> None:
        from hermes_cli.web_routers.nexus import NexusPolicyUpdateReq

        req = NexusPolicyUpdateReq(permission_mode="turbo")
        self.assertEqual(req.permission_mode, "turbo")


class NexusAndProofLiveDataTests(unittest.TestCase):
    def test_nexus_telemetry_and_proof_card_surface_real_session_evidence(self) -> None:
        real_home = REPO_ROOT / "data" / "indra-auto-home"
        if not (real_home / "state.db").is_file():
            self.skipTest("data/indra-auto-home/state.db absent")

        from starlette.requests import Request
        from hermes_cli.web_routers import nexus as nx

        orig_home = os.environ.get("HERMES_HOME")
        os.environ["HERMES_HOME"] = str(real_home)
        try:
            scope = {"type": "http", "method": "GET", "path": "/api/nexus/telemetry", "query_string": b"", "headers": []}
            req = Request(scope)
            with mock.patch.object(nx, "require_token", return_value=None):
                tel = nx.nexus_telemetry(req)
                sched = nx.nexus_schedules(req)
                card = nx.proof_card_generate(nx.ProofCardReq(), req)

            self.assertIn("live_sessions_summary", tel)
            self.assertGreater(tel["live_sessions_summary"]["total_tool_calls"], 0)
            self.assertGreaterEqual(len(tel["evidence_records"]), 1)
            self.assertIn("official_tbench", tel["benchmark_summary"])
            self.assertIn("sota_rag", tel["benchmark_summary"])
            self.assertIn("evidence_records", sched)
            self.assertGreaterEqual(len(sched["evidence_records"]), 1)
            self.assertTrue(card.get("sha256_receipt"))
            self.assertIn(card.get("execution_mode"), {"Live Run", "Live Session Evidence"})
            self.assertFalse(card.get("is_mock"))
        finally:
            if orig_home is None:
                os.environ.pop("HERMES_HOME", None)
            else:
                os.environ["HERMES_HOME"] = orig_home


class ToolOutputLimitsHotReloadTests(unittest.TestCase):
    def test_tool_output_limits_reload_when_config_changes(self) -> None:
        from tools import tool_output_limits as tol

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.yaml"
            cfg_path.write_text("tool_output:\n  max_bytes: 12345\n", encoding="utf-8")
            tol._reset_tool_output_limits_cache()
            with mock.patch("hermes_cli.config.get_config_path", return_value=cfg_path), \
                 mock.patch.dict(os.environ, {"HERMES_HOME": tmp}):
                self.assertEqual(tol.get_max_bytes(), 12345)
                cfg_path.write_text("tool_output:\n  max_bytes: 23456\n  max_lines: 500\n", encoding="utf-8")
                st = cfg_path.stat()
                os.utime(cfg_path, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
                self.assertEqual(tol.get_max_bytes(), 23456)
                self.assertEqual(tol.get_max_lines(), 500)


if __name__ == "__main__":
    unittest.main()
