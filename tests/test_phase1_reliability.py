import os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

from app.tool_reliability import CircuitBreaker, fingerprint, validate_payload, schema_diff
from app.auto_evidence import emit_evidence, probe_http, sha256_file, split_latency

SCHEMA = {"type": "function", "function": {"name": "propose_write", "parameters": {
    "type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
    "required": ["path", "content"]}}}


class ReliabilityTests(unittest.TestCase):
    def test_hollow_payload_rejected_with_schema_diff(self):
        err = validate_payload("propose_write", {"path": "a.txt"}, SCHEMA)
        self.assertIsNotNone(err)
        self.assertEqual(err["code"], "payload_dropped")
        self.assertIn("content", err["schema_diff"]["missing"])
        self.assertIn("8000", err["hint"])  # chunking hint present

    def test_valid_payload_passes(self):
        self.assertIsNone(validate_payload("propose_write", {"path": "a.txt", "content": "x"}, SCHEMA))

    def test_non_object_payload_rejected(self):
        err = validate_payload("propose_write", "nope", SCHEMA)
        self.assertEqual(err["code"], "payload_not_object")

    def test_empty_required_field_rejected(self):
        err = validate_payload("propose_write", {"path": "a.txt", "content": ""}, SCHEMA)
        self.assertEqual(err["code"], "payload_empty")

    def test_breaker_trips_after_two_identical_failures(self):
        cb = CircuitBreaker(threshold=2)
        args = {"path": "a.txt", "content": "x"}
        cb.record("propose_write", args, "tool_error")
        self.assertIsNone(cb.check("propose_write", args))
        cb.record("propose_write", args, "tool_error")
        hit = cb.check("propose_write", args)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["code"], "circuit_open")
        self.assertEqual(cb.trips, 1)

    def test_breaker_resets_on_success_and_varies_on_new_shape(self):
        cb = CircuitBreaker(threshold=2)
        cb.record("t", {"path": "a"}, "tool_error"); cb.record("t", {"path": "a"}, "tool_error")
        self.assertIsNotNone(cb.check("t", {"path": "a"}))
        # different shape -> different fingerprint -> allowed
        self.assertIsNone(cb.check("t", {"path": "b", "content": "y"}))
        cb.record("t", {"path": "a"}, "ok")
        self.assertIsNone(cb.check("t", {"path": "a"}))

    def test_fingerprint_stable_and_shape_sensitive(self):
        self.assertEqual(fingerprint("t", {"a": 1}), fingerprint("t", {"a": 1}))
        self.assertNotEqual(fingerprint("t", {"a": 1}), fingerprint("t", {"a": 22, "b": 3}))

    def test_schema_diff_reports_sizes(self):
        d = schema_diff(SCHEMA, {"path": "abc"})
        self.assertEqual(d["received_sizes"]["path"], 3)
        self.assertIn("content", d["missing"])


class ValidatorErrorTests(unittest.TestCase):
    def _reload_tools(self, wsdir):
        import importlib, app.tools as tools
        with patch.dict(os.environ, {"INDRA_WORKSPACE": wsdir}):
            importlib.reload(tools)
        return tools

    def test_missing_args_error_has_counts_and_diff(self):
        with tempfile.TemporaryDirectory() as d:
            tools = self._reload_tools(d)
            with self.assertRaises(ValueError) as ctx:
                tools.validate_tool_arguments("propose_write", {"path": "a.txt"})
            msg = str(ctx.exception)
            self.assertIn("schema_diff", msg)
            self.assertIn("content", msg)
            self.assertIn("NOT executed", msg)

    def test_oversize_content_error_has_exact_count_and_over_by(self):
        with tempfile.TemporaryDirectory() as d:
            tools = self._reload_tools(d)
            big = "x" * (tools.MAX_FILE_BYTES + 5)
            with self.assertRaises(ValueError) as ctx:
                tools.validate_tool_arguments("propose_write", {"path": "a.txt", "content": big})
            msg = str(ctx.exception)
            self.assertIn(str(tools.MAX_FILE_BYTES + 5), msg)
            self.assertIn("over by 5", msg)


class DocsSeedingTests(unittest.TestCase):
    def test_ensure_workspace_seeds_docs_idempotently(self):
        import importlib, app.tools as tools
        with tempfile.TemporaryDirectory() as d:
            with patch.dict(os.environ, {"INDRA_WORKSPACE": d}):
                importlib.reload(tools)
                root = tools.ensure_workspace()
                self.assertTrue(tools.seed_workspace_docs())
                self.assertTrue((root / "docs" / "INDEX.md").is_file())
                self.assertTrue((root / "docs" / "WORKSPACE_UPGRADE.md").is_file())
                before = (root / "docs" / "INDEX.md").read_bytes()
                (root / "docs" / "INDEX.md").write_text("USER EDIT")
                self.assertFalse(tools.seed_workspace_docs())  # must NOT overwrite user edit
                self.assertEqual((root / "docs" / "INDEX.md").read_text(), "USER EDIT")
                self.assertGreater(len(before), 100)


class AutoEvidenceTests(unittest.TestCase):
    def test_emit_evidence_hashes_match_disk_and_latency_splits(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / "site.html").write_text("<html>ok</html>", encoding="utf-8")
            run = {"run_id": "r1", "status": "completed", "model": "test-model", "profile": "deep",
                   "duration_ms": 1000, "steps": 3, "tool_calls": 2,
                   "trace": [{"tool": "read_file", "category": "ok", "duration_ms": 100},
                             {"tool": "propose_write", "category": "ok", "duration_ms": 250}]}
            out = emit_evidence(run, ["site.html", "missing.txt"], ws)
            text = out.read_text(encoding="utf-8")
            self.assertIn(sha256_file(ws / "site.html")[:16], text)
            self.assertIn("MISSING", text)
            self.assertIn("350", text)  # summed tool ms
            split = split_latency(run["trace"])
            self.assertEqual(split["tool_ms"], 350)

    def test_probe_http_degrades_gracefully(self):
        r = probe_http("http://127.0.0.1:9/nope", timeout=2)
        self.assertIn("status", r)
        self.assertIn("duration_ms", r)


if __name__ == "__main__":
    unittest.main()
