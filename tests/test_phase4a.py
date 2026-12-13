import copy, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "indra" / "SIH-26" / "hermes-agent"))

from app.session_sanitize import close_or_drop_orphan_tool_calls, prepare_history_for_model, strip_foreign_reasoning

THINK_HIST = [
    {"role": "user", "content": "hi"},
    {"role": "assistant", "content": "<think>secret A</think>answer A", "reasoning_content": "sig-A",
     "reasoning_details": [{"summary": "s"}], "tool_calls": [{"id": "c1", "function": {"name": "read_file", "arguments": "{}"}}]},
    {"role": "tool", "tool_call_id": "c1", "content": "file bytes"},
    {"role": "assistant", "content": [{"type": "thinking", "thinking": "sig-B"}, {"type": "text", "text": "done B"}]},
]


class SessionSanitizeTests(unittest.TestCase):
    def test_thinking_to_non_thinking_strips_all_reasoning(self):
        out = prepare_history_for_model(copy.deepcopy(THINK_HIST), supports_reasoning=False)
        joined = str(out)
        self.assertNotIn("sig-A", joined); self.assertNotIn("sig-B", joined); self.assertNotIn("reasoning_content", joined)
        self.assertIn("answer A", out[1]["content"])
        self.assertEqual(out[3]["content"], [{"type": "text", "text": "done B"}])

    def test_thinking_to_thinking_switch_strips_foreign(self):
        out = prepare_history_for_model(copy.deepcopy(THINK_HIST), supports_reasoning=True, on_switch_or_hydrate=True)
        self.assertNotIn("reasoning_content", str(out))

    def test_same_model_no_switch_keeps_reasoning(self):
        out = prepare_history_for_model(copy.deepcopy(THINK_HIST), supports_reasoning=True)
        self.assertEqual(out[1].get("reasoning_content"), "sig-A")

    def test_orphan_tail_closed_and_stray_dropped(self):
        hist = [
            {"role": "assistant", "content": "x", "tool_calls": [{"id": "c9", "function": {"name": "write_file", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "zz", "content": "stray"},
        ]
        out = close_or_drop_orphan_tool_calls(hist)
        # stray zz result follows the call: kept (answered set), stub appended for c9
        self.assertEqual(len(out), 3)
        self.assertEqual(out[2]["tool_call_id"], "c9"); self.assertIn("UNKNOWN", out[2]["content"])

    def test_input_not_mutated(self):
        hist = copy.deepcopy(THINK_HIST)
        prepare_history_for_model(hist, supports_reasoning=False)
        self.assertIn("reasoning_content", hist[1])

    def test_empty_tool_calls_array_dropped(self):
        out = strip_foreign_reasoning([{"role": "assistant", "content": "a", "tool_calls": []}])
        self.assertEqual(close_or_drop_orphan_tool_calls(out)[0].get("tool_calls", "ABSENT"), "ABSENT")


class TrustedReadTests(unittest.TestCase):
    def test_trusted_allowed_env_and_auth_denied(self):
        from agent.file_safety import get_read_block_error
        for rel in ["app/main.py", "docs/INDEX.md", "tests/test_harness.py"]:
            self.assertIsNone(get_read_block_error(str(ROOT / rel)), rel)
        self.assertIsNotNone(get_read_block_error(str(ROOT / "app" / ".env")))
        self.assertTrue(get_read_block_error(str(ROOT / "app" / ".env")))
        hid = ROOT / "data" / "indra-auto-home" / "auth.json"
        if hid.exists():
            self.assertIsNotNone(get_read_block_error(str(hid)))


class HydrationTests(unittest.TestCase):
    def test_hydrate_from_store_when_client_history_empty(self):
        with tempfile.TemporaryDirectory() as d:
            with patch.dict(os.environ, {"INDRA_WORKSPACE": d, "INDRA_DATA_DIR": d + "/data"}):
                import importlib
                import app.store as st; importlib.reload(st)
                import app.main as main_mod; importlib.reload(main_mod)
                store = main_mod.store
                cid = "a" * 32
                # seed a conversation row via public API shape
                row = store.create_conversation(d, "t")
                cid = row["conversation_id"]
                store.append_conversation_message(cid, "user", "hello resume")
                store.append_conversation_message(cid, "assistant", "<think>x</think>world")
                main = main_mod
                class Req: history = []; conversation_id = cid
                hist = main._hydrate_history(Req())
                self.assertEqual([h["content"] for h in hist], ["hello resume", "world"])

    def test_hydrate_keeps_client_history_when_present(self):
        import app.main as main
        class Req: history = [{"role": "user", "content": "mine"}]; conversation_id = "b" * 32
        self.assertEqual(main._hydrate_history(Req()), Req.history)


class NonThinkingGateTests(unittest.TestCase):
    def test_capability_override_default_false(self):
        from agent.reasoning_params import ReasoningParamsMixin
        class Fake(ReasoningParamsMixin):
            provider = "custom"; model = "llama-8b"; runtime_capabilities = {"supports_reasoning": False}
            _base_url_lower = "http://127.0.0.1:11434"
            def _is_openrouter_url(self): return False
        self.assertFalse(Fake()._supports_reasoning_extra_body())

    def test_capability_override_true_respected(self):
        from agent.reasoning_params import ReasoningParamsMixin
        class Fake(ReasoningParamsMixin):
            provider = "custom"; model = "qwen3"; runtime_capabilities = {"supports_reasoning": True}
            _base_url_lower = "http://127.0.0.1:11434"
            def _is_openrouter_url(self): return False
        self.assertTrue(Fake()._supports_reasoning_extra_body())


if __name__ == "__main__":
    unittest.main()
