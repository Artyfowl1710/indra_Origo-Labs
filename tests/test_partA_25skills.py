"""Regression tests for Part A harness/config fixes and the 25-skill pack."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HROOT = ROOT / "indra" / "SIH-26" / "hermes-agent"
for p in (str(ROOT), str(HROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("HERMES_HOME", str(ROOT / "data" / "indra-auto-home"))


class TestPartAHarnessFixes(unittest.TestCase):
    def test_a1_dashboard_workspace_rules_injected(self) -> None:
        from tui_gateway.server import _dashboard_workspace_rules

        cwd = Path("C:/Users/example/workspace").resolve()
        rules = _dashboard_workspace_rules(cwd)
        self.assertIn(f"Active cwd: `{cwd}`", rules)
        self.assertIn(f"`{cwd.name}`", rules)
        self.assertIn("always use forward slashes (`C:/...`)", rules)
        self.assertIn("outputs/", rules)
        self.assertIn("exit_code == 0", rules)

    def test_a1_dashboard_terminal_cwd_is_shared_by_gateway_and_agent_ids(self) -> None:
        from tools import terminal_tool
        from tui_gateway.server import _register_dashboard_terminal_cwd

        with tempfile.TemporaryDirectory() as tmp:
            expected = str(Path(tmp).resolve())
            _register_dashboard_terminal_cwd("gateway-session", "agent-session", tmp)
            try:
                self.assertEqual(terminal_tool.get_session_cwd("gateway-session"), expected)
                self.assertEqual(terminal_tool.get_session_cwd("agent-session"), expected)
            finally:
                terminal_tool.clear_session_cwd("gateway-session")
                terminal_tool.clear_session_cwd("agent-session")

    def test_a2_identical_call_guardrail_even_on_exit_zero(self) -> None:
        from agent.tool_guardrails import ToolCallGuardrailConfig, ToolCallGuardrailController

        cfg = ToolCallGuardrailConfig.from_mapping(
            {
                "warnings_enabled": True,
                "hard_stop_enabled": True,
                "warn_after": {"identical_call": 2},
                "hard_stop_after": {"identical_call": 3},
            }
        )
        self.assertEqual(cfg.identical_call_warn_after, 2)
        self.assertEqual(cfg.identical_call_halt_after, 3)

        ctrl = ToolCallGuardrailController(cfg)
        args = {"command": "echo ok"}
        # Even with distinct outputs (simulating timestamps on exit_code == 0):
        obs1 = ctrl.observe_call("terminal", args, "ok ts=1", failed=False)
        self.assertIsNone(obs1.notice)
        self.assertIsNone(ctrl.halt_decision)

        obs2 = ctrl.observe_call("terminal", args, "ok ts=2", failed=False)
        self.assertIsNotNone(obs2.notice)
        self.assertIn("2nd consecutive identical call", obs2.notice)
        self.assertIsNone(ctrl.halt_decision)

        # Intervening different call resets the streak cleanly.
        obs_reset = ctrl.observe_call("terminal", {"command": "echo other"}, "other", failed=False)
        self.assertIsNone(obs_reset.notice)
        self.assertIsNone(ctrl.halt_decision)

        # 3 consecutive identical calls halt cleanly.
        ctrl.observe_call("terminal", args, "ok ts=3", failed=False)
        ctrl.observe_call("terminal", args, "ok ts=4", failed=False)
        ctrl.observe_call("terminal", args, "ok ts=5", failed=False)
        self.assertIsNotNone(ctrl.halt_decision)
        self.assertEqual(ctrl.halt_decision.code, "identical_call_streak_halt")

        # Repeatable pollers remain exempt.
        poll_ctrl = ToolCallGuardrailController(cfg)
        for i in range(4):
            pobs = poll_ctrl.observe_call("process_manage", {"action": "poll"}, f"tick {i}", failed=False)
            self.assertIsNone(pobs.notice)
        self.assertIsNone(poll_ctrl.halt_decision)

    def test_a3_artifact_verification_strict_disk_and_traversal_block(self) -> None:
        from hermes_cli.web_routers import indra_workspace as iw

        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp) / "ws"
            out = cwd / "outputs"
            out.mkdir(parents=True)
            real_pdf = out / "report.pdf"
            real_pdf.write_bytes(b"%PDF-1.4 test")
            real_csv = cwd / "data.csv"
            real_csv.write_text("a,b\n1,2\n", encoding="utf-8")
            outside = Path(tmp) / "secret.pdf"
            outside.write_bytes(b"secret")

            fake_req = SimpleNamespace(query_params={})
            fake_home = Path(tmp) / "home"
            fake_home.mkdir()
            fake_policy = SimpleNamespace(locked_root=None)

            with (
                patch.object(iw, "_artifact_base_roots", return_value=(SimpleNamespace(home=fake_home), [(cwd, True), (fake_home, False)])),
                patch("hermes_cli.web_server_files._managed_files_policy", return_value=fake_policy),
                patch.object(iw, "require_token", return_value=None),
            ):
                body = iw.ArtifactVerifyBody(
                    paths=[
                        "outputs/report.pdf",
                        "report.pdf",
                        "data.csv",
                        "outputs/hallucinated.pdf",
                        "../secret.pdf",
                        str(outside),
                        "https://example.com/report.pdf",
                    ]
                )
                res = iw.verify_artifacts(body, fake_req)
                verified = res["verified"]
                self.assertIn("outputs/report.pdf", verified)
                self.assertIn("report.pdf", verified)
                self.assertIn("data.csv", verified)
                self.assertNotIn("outputs/hallucinated.pdf", verified)
                self.assertNotIn("../secret.pdf", verified)
                self.assertNotIn(str(outside), verified)
                self.assertNotIn("https://example.com/report.pdf", verified)
                self.assertEqual(Path(verified["outputs/report.pdf"]).resolve(), real_pdf.resolve())
                self.assertEqual(Path(verified["data.csv"]).resolve(), real_csv.resolve())

    def test_a4_supports_reasoning_false_omits_reasoning_effort(self) -> None:
        import importlib.util
        import yaml
        from agent.reasoning_params import lookup_supports_reasoning

        cfg_path = ROOT / "data" / "indra-auto-home" / "config.yaml"
        if cfg_path.is_file():
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        else:
            # CI does not check in private local data/indra-auto-home/config.yaml.
            cfg = {
                "providers": {
                    "my-ollama": {
                        "models": {
                            "hermes-3-llama-8b:latest": {"supports_reasoning": False},
                            "origo-gemma2:latest": {"supports_reasoning": False},
                        }
                    },
                    "origo-local": {"models": {"origo-vision": {"supports_reasoning": False}}},
                    "my-quantized-klm": {"models": {"indra-k2-3.7b-q4km": {"temperature": 0.2}}},
                }
            }
        self.assertIs(lookup_supports_reasoning("my-ollama", "hermes-3-llama-8b:latest", cfg), False)
        self.assertIs(lookup_supports_reasoning("my-ollama", "origo-gemma2:latest", cfg), False)
        self.assertIs(lookup_supports_reasoning("origo-local", "origo-vision", cfg), False)
        # k2-3.7b stays unset so explicit low reasoning_effort can still pass through.
        self.assertIsNone(lookup_supports_reasoning("my-quantized-klm", "indra-k2-3.7b-q4km", cfg))

        spec = importlib.util.spec_from_file_location(
            "custom_provider_test",
            str(HROOT / "plugins" / "model-providers" / "custom" / "__init__.py"),
        )
        mod = importlib.util.module_from_spec(spec)
        with patch("providers.register_provider", lambda *a, **k: None):
            spec.loader.exec_module(mod)
        profile = mod.CustomProfile(name="custom", aliases=(), env_vars=(), base_url="")

        # Off / none omits reasoning_effort entirely and skips think on non-thinking models.
        eb, tl = profile.build_api_kwargs_extras(
            reasoning_config={"enabled": False, "effort": "none"},
            supports_reasoning=False,
            base_url="http://127.0.0.1:11434/v1",
        )
        self.assertNotIn("reasoning_effort", tl)
        self.assertNotIn("think", eb)

        # Explicit "low" still passes through for models that need it (e.g. indra-k2-3.7b-q4km).
        eb2, tl2 = profile.build_api_kwargs_extras(
            reasoning_config={"effort": "low"},
            supports_reasoning=False,
            base_url="http://127.0.0.1:8100/v1",
        )
        self.assertEqual(tl2.get("reasoning_effort"), "low")
        self.assertNotIn("think", eb2)

    def test_a5_read_file_budget_capped_without_spillover_loop(self) -> None:
        from tools.budget_config import DEFAULT_BUDGET, PINNED_THRESHOLDS, READ_FILE_MAX_RESULT_CHARS, budget_for_context_window
        from tools.tool_result_storage import PERSISTED_OUTPUT_TAG, maybe_persist_tool_result

        self.assertNotIn("read_file", PINNED_THRESHOLDS)
        self.assertEqual(DEFAULT_BUDGET.resolve_threshold("read_file"), READ_FILE_MAX_RESULT_CHARS)
        self.assertLess(DEFAULT_BUDGET.resolve_threshold("read_file"), float("inf"))

        b32k = budget_for_context_window(32768)
        cap_32k = b32k.resolve_threshold("read_file")
        self.assertEqual(cap_32k, int(32768 * 4 * 0.15))

        huge = "A" * 50_000
        out = maybe_persist_tool_result(huge, "read_file", "call_test_rf", config=b32k)
        self.assertNotIn(PERSISTED_OUTPUT_TAG, out)
        self.assertIn("read_file truncated", out)
        self.assertLessEqual(len(out), cap_32k + 64)


if __name__ == "__main__":
    unittest.main()
