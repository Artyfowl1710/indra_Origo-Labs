"""Phase 5 offline unit & integration tests covering all 6 Fireworks Nexus components."""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
HERMES_ROOT = ROOT / "indra" / "SIH-26" / "hermes-agent"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(HERMES_ROOT) not in sys.path:
    sys.path.insert(0, str(HERMES_ROOT))

from agent import auto_evidence, failure_museum, fireworks_nexus, nexus_scheduler, skeptic_verifier  # noqa: E402
from origo_runtime.rag import RAGEngine  # noqa: E402
import scripts.bench_tbench_muse_ember as tbench_script  # noqa: E402


class Phase5FireworksNexusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "state.db"
        self.workspace = self.root / "workspace"
        self.workspace.mkdir(parents=True, exist_ok=True)
        (self.workspace / "app_out.txt").write_text("Output verified on disk.\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_component1_nexus_client_telemetry_and_phase4a_hotswap(self):
        captured_bodies = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            captured_bodies.append(body)
            if body.get("stream"):
                sse = (
                    'data: {"choices":[{"delta":{"content":"Fast "}}]}\n\n'
                    'data: {"choices":[{"delta":{"content":"Nexus"}}],"usage":{"prompt_tokens":120,"completion_tokens":32,"prompt_tokens_details":{"cached_tokens":60}}}\n\n'
                    "data: [DONE]\n\n"
                )
                return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
            return httpx.Response(
                200,
                json={
                    "model": body.get("model"),
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": "OK"}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20, "prompt_tokens_details": {"cached_tokens": 40}},
                },
            )

        client = fireworks_nexus.FireworksNexusClient(
            provider="fireworks",
            api_key="fw-test-key",
            model="custom-fw-model",
            base_url="https://custom.fireworks.test/v1",
            db_path=self.db_path,
            http_transport=httpx.MockTransport(handler),
        )

        # Conversation carrying foreign reasoning fields across hot-swap
        history = [
            {"role": "user", "content": "Check status"},
            {"role": "assistant", "content": "Checking", "reasoning_content": "secret chain of thought"},
        ]
        res1 = client.chat_completion(history, run_id="r_stream", stream=True)
        self.assertEqual(res1["message"]["content"], "Fast Nexus")
        # Phase 4A default-False gate stripped reasoning_content before outbound HTTP send
        self.assertNotIn("reasoning_content", captured_bodies[0]["messages"][1])
        self.assertEqual(res1["telemetry"]["cached_tokens"], 60)
        self.assertGreater(res1["telemetry"]["estimated_savings_usd"], 0.0)

        # Hot-swap mid-chat: Fireworks -> Requesty -> OpenRouter -> Local
        client.hot_swap(provider="requesty", api_key="req-test-key", model="req-test-model", base_url="https://req.test/v1")
        res2 = client.chat_completion(history, run_id="r_req", stream=False)
        self.assertEqual(res2["telemetry"]["provider"], "requesty")

        client.hot_swap(provider="openrouter", api_key="or-test-key", model="or-test-model", base_url="https://or.test/v1")
        client.hot_swap(provider="local", model="local-test-model", base_url="http://127.0.0.1:8100/v1")
        res3 = client.chat_completion(history, run_id="r_loc", stream=False)
        self.assertEqual(res3["telemetry"]["provider"], "local")

        summary = fireworks_nexus.summarize_nexus_telemetry(db_path=self.db_path)
        self.assertEqual(summary["calls"], 3)
        self.assertEqual(summary["total_cached_tokens"], 140)
        self.assertGreater(summary["total_savings_usd"], 0.0)

    def test_component1_no_hardcoded_fireworks_config_and_nexus_auto_modes(self):
        # Verify source files contain zero hardcoded Fireworks model defaults
        fw_src = (HERMES_ROOT / "agent" / "fireworks_nexus.py").read_text(encoding="utf-8")
        nexus_tsx = (HERMES_ROOT / "web" / "src" / "pages" / "NexusPage.tsx").read_text(encoding="utf-8")
        for forbidden in ("deepseek-v3p1", "muse-ember-1.1:free", "nemotron-3.5-lightning"):
            self.assertNotIn(forbidden, fw_src)
            self.assertNotIn(forbidden, nexus_tsx)

        iso_home = self.root / "cfg_home"
        iso_home.mkdir(parents=True, exist_ok=True)
        (iso_home / "config.yaml").write_text(
            "model:\n"
            "  provider: fireworks\n"
            "  default: user-open-model\n"
            "nexus:\n"
            "  routing_mode: open_and_closed\n"
            "  open_model: user-nexus-open\n"
            "  hybrid_model: user-nexus-hybrid\n",
            encoding="utf-8",
        )
        with patch.dict(
            os.environ,
            {
                "HERMES_HOME": str(iso_home),
                "FIREWORKS_API_KEY": "fw-dynamic-key",
                "FIREWORKS_BASE_URL": "https://custom-nexus.example/v1",
                "FIREWORKS_NEXUS_MODEL": "",
                "FIREWORKS_NEXUS_OPEN_MODEL": "",
                "FIREWORKS_NEXUS_HYBRID_MODEL": "",
            },
            clear=False,
        ):
            t_open = fireworks_nexus.resolve_nexus_target(provider="fireworks", nexus_mode="open_weight")
            self.assertEqual(t_open["api_key"], "fw-dynamic-key")
            self.assertEqual(t_open["base_url"], "https://custom-nexus.example/v1")
            self.assertEqual(t_open["model"], "user-nexus-open")

            t_hybrid = fireworks_nexus.resolve_nexus_target(provider="fireworks", nexus_mode="open_and_closed")
            self.assertEqual(t_hybrid["model"], "user-nexus-hybrid")

            desc = fireworks_nexus.describe_nexus_config()
            self.assertTrue(desc["fireworks_configured"])
            self.assertEqual(desc["nexus_modes"]["open_weight"]["model"], "user-nexus-open")
            self.assertEqual(desc["nexus_modes"]["open_and_closed"]["model"], "user-nexus-hybrid")

            # Explicit env var overrides config.yaml cleanly
            with patch.dict(os.environ, {"FIREWORKS_NEXUS_MODEL": "env-override-nexus"}, clear=False):
                t_env = fireworks_nexus.resolve_nexus_target(provider="fireworks")
                self.assertEqual(t_env["model"], "env-override-nexus")

    def test_component3_skeptic_independent_verify_bounded_retry_and_abstain(self):
        seen_payloads = []

        def skeptic_handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            seen_payloads.append(body)
            # Deliver VERIFIED JSON on clean run; also prove response_format json_object was sent
            return httpx.Response(
                200,
                json={
                    "model": "skeptic-m",
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": json.dumps({
                        "verdict": "VERIFIED", "confidence": "HIGH", "issues": [], "evidence_checked": ["llm_check"]
                    })}}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 20},
                },
            )

        s_client = fireworks_nexus.FireworksNexusClient(
            provider="fireworks",
            api_key="fw-test",
            model="skeptic-fast-nonthinking",
            base_url="https://api.fireworks.test/v1",
            supports_reasoning=False,
            db_path=self.db_path,
            http_transport=httpx.MockTransport(skeptic_handler),
        )
        verifier = skeptic_verifier.SkepticVerifier(client=s_client, db_path=self.db_path)

        # Case 1: Builder prose NEVER leaks; failed test skips Attempt 1 LLM Skeptic call and runs bounded auto-fix
        def flaky_builder(goal, fix_issues):
            if not fix_issues:
                return {
                    "answer": "PROSE_MARKER_DO_NOT_LEAK",
                    "ground_truth": {"test_runs": [{"name": "suite", "exit_code": 1, "passed": 0, "failed": 1}]},
                }
            return {
                "answer": "SECOND_PROSE_MARKER",
                "ground_truth": {
                    "test_runs": [{"name": "suite", "exit_code": 0, "passed": 5, "failed": 0}],
                    "disk_hashes": [{"path": "app_out.txt", "exists": True, "bytes": 24, "sha256": auto_evidence.sha256_file(self.workspace / "app_out.txt")}],
                },
            }

        outcome = skeptic_verifier.run_builder_with_skeptic(goal="Build & verify feature", builder_fn=flaky_builder, skeptic=verifier, run_id="r_fix")
        self.assertEqual(outcome["verdict"], "VERIFIED")
        self.assertEqual(outcome["attempts"], 2)
        self.assertTrue(outcome["fix_loop_used"])
        self.assertTrue(outcome["auto_fix_resolved"])
        # Attempt 1 skipped LLM call cleanly; only Attempt 2 hit Skeptic LLM
        self.assertEqual(len(seen_payloads), 1)
        self.assertEqual(seen_payloads[0].get("response_format"), {"type": "json_object"})
        self.assertNotIn("PROSE_MARKER_DO_NOT_LEAK", seen_payloads[0]["messages"][-1]["content"])

        # Case 2: Failing twice degrades honestly to ABSTAIN without extra LLM burn on local test failure
        calls = {"n": 0}
        def always_broken_builder(goal, fix_issues):
            calls["n"] += 1
            return {
                "answer": "Everything works!",
                "ground_truth": {"test_runs": [{"name": "e2e", "exit_code": 1, "passed": 0, "failed": 1}]},
            }

        abstain_out = skeptic_verifier.run_builder_with_skeptic(goal="Impossible task", builder_fn=always_broken_builder, skeptic=verifier, run_id="r_abs")
        self.assertEqual(abstain_out["verdict"], "ABSTAIN")
        self.assertEqual(abstain_out["attempts"], 2)
        self.assertEqual(calls["n"], 2)
        self.assertEqual(len(seen_payloads), 1)

        # Case 3: Clean passing deterministic checks with empty LLM content resolves VERIFIED instead of false ABSTAIN
        def empty_content_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "model": "reasoning-exhausted",
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": ""}}],
                    "usage": {"prompt_tokens": 40, "completion_tokens": 10},
                },
            )
        empty_client = fireworks_nexus.FireworksNexusClient(
            provider="fireworks",
            api_key="fw-test",
            model="skeptic-test",
            base_url="https://api.fireworks.test/v1",
            db_path=self.db_path,
            http_transport=httpx.MockTransport(empty_content_handler),
        )
        v_empty = skeptic_verifier.SkepticVerifier(client=empty_client, db_path=self.db_path)
        clean_pass = v_empty.verify(
            goal="Clean verification",
            ground_truth={
                "test_runs": [{"name": "unit", "exit_code": 0, "passed": 4, "failed": 0}],
                "disk_hashes": [{"path": "app_out.txt", "exists": True, "bytes": 24, "sha256": auto_evidence.sha256_file(self.workspace / "app_out.txt")}],
            },
        )
        self.assertEqual(clean_pass["verdict"], "VERIFIED")
        self.assertIn("deterministic_precheck:passed", clean_pass["evidence_checked"])

        # Skeptic catches were logged automatically to Failure Museum
        fm = failure_museum.get_failure_museum_summary(db_path=self.db_path)
        self.assertGreaterEqual(fm["total_lessons"], 1)
        self.assertTrue(any(l["category"] == "skeptic_catch" for l in fm["lessons"]))

    def test_component4_failure_museum_recall_and_prevention_counter(self):
        l1 = failure_museum.record_failure_event(
            signature="circuit_trip:read_file",
            category="circuit_trip",
            root_cause="Repeated missing path reads.",
            fix_rule="List directory before calling read_file on unknown paths.",
            db_path=self.db_path,
        )
        self.assertEqual(l1["times_seen"], 1)
        recalled = failure_museum.recall_lessons("read_file missing path directory", limit=3, db_path=self.db_path)
        self.assertEqual(len(recalled), 1)
        block = failure_museum.format_guardrail_block(recalled)
        self.assertIn("List directory before calling read_file", block)
        self.assertNotIn("\u2014", block)

        credited = failure_museum.mark_lessons_prevented(recalled, hit_signatures=set(), run_clean=True, db_path=self.db_path)
        self.assertEqual(credited["prevented_count"], 1)
        self.assertGreater(credited["seconds_saved"], 0)
        for idx in range(6):
            failure_museum.record_failure_event(
                signature=f"verbose_sig_{idx}",
                category="tool_error",
                root_cause=f"Verbose incident {idx} " + ("x" * 180),
                fix_rule=f"Rule {idx}: validate directory entries and run bounded pytest checks before returning. " + ("y" * 200),
                db_path=self.db_path,
            )
        recalled_many = failure_museum.recall_lessons("read_file verbose rule directory pytest", limit=5, db_path=self.db_path)
        capped_block = failure_museum.format_guardrail_block(recalled_many, max_tokens=300)
        approx_tokens = (len(capped_block) + 3) // 4
        self.assertLessEqual(approx_tokens, 300)
        self.assertLessEqual(len(capped_block.splitlines()), 4)  # header + max 3 compact rules

        summary = failure_museum.get_failure_museum_summary(db_path=self.db_path)
        self.assertEqual(summary["total_prevented"], 1)

    def test_component2_and_5_end_to_end_pipeline_rbac_telegram_and_api(self):
        # Seed RAG with denied secret + EWV restricted doc + read_allowed doc
        rag = RAGEngine(self.root / "ragdata")
        rag.ingest_bytes("top_secret.txt", "text/plain", b"TOPSECRET_ALPHA_CANARY do not leak", source_path="docs/secret/top.txt")
        rag.ingest_bytes("ewv_only.txt", "text/plain", b"EWV_RAW_SECRET_CANARY salary table", source_path="docs/hr/salary.txt")
        rag.ingest_bytes("public.txt", "text/plain", b"Indra sprint brief public notes.", source_path="docs/public.txt")
        rag.acl_upsert("docs/secret", "denied")
        rag.acl_upsert("docs/public.txt", "read_allowed")

        outbound_cloud_prompts = []
        telegram_payloads = []

        def nexus_handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            outbound_cloud_prompts.append(json.dumps(body["messages"]))
            sys_msg = body["messages"][0]["content"]
            if "Independent Skeptic Verifier" in sys_msg:
                content = json.dumps({"verdict": "VERIFIED", "confidence": "HIGH", "issues": [], "evidence_checked": ["rbac_ok"]})
            else:
                content = json.dumps({"summary": "Daily brief prepared safely.", "proposed_changes": [{"path": "app_out.txt", "note": "refresh"}]})
            return httpx.Response(
                200,
                json={
                    "model": "accounts/fireworks/models/deepseek-v3p1",
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
                    "usage": {"prompt_tokens": 140, "completion_tokens": 45, "prompt_tokens_details": {"cached_tokens": 70}},
                },
            )

        def tg_handler(request: httpx.Request) -> httpx.Response:
            telegram_payloads.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 42}})

        mock_client = fireworks_nexus.FireworksNexusClient(
            provider="fireworks",
            api_key="fw-test",
            model="test-nexus-model",
            base_url="https://api.fireworks.test/v1",
            db_path=self.db_path,
            http_transport=httpx.MockTransport(nexus_handler),
        )

        # Seed a lesson to verify pre-run guardrail recall + prevention credit
        failure_museum.record_failure_event(
            signature="tool_error:notes",
            category="tool_error",
            root_cause="Unchecked brief formatting.",
            fix_rule="Check disk artifacts and sprint brief notes carefully.",
            db_path=self.db_path,
        )

        sched = nexus_scheduler.create_or_update_schedule(
            name="Daily 9AM Chief-of-Staff",
            cron_expr="0 9 * * *",
            task_prompt="Check sprint brief salary secret notes and verify output.",
            require_approval=True,
            notify_telegram=True,
            provider="fireworks",
            db_path=self.db_path,
        )

        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "123456:FAKE_TOKEN", "TELEGRAM_ALLOWED_USERS": "999888"}, clear=False):
            run_out = nexus_scheduler.run_schedule_now(
                sched["id"],
                db_path=self.db_path,
                rag_engine=rag,
                workspace=self.workspace,
                builder_client=mock_client,
                skeptic_client=mock_client,
                telegram_transport=httpx.MockTransport(tg_handler),
            )

        # Verify zero RBAC secret text ever left laptop to Fireworks Nexus
        joined_outbound = "\n".join(outbound_cloud_prompts)
        self.assertNotIn("TOPSECRET_ALPHA_CANARY", joined_outbound)
        self.assertNotIn("EWV_RAW_SECRET_CANARY", joined_outbound)
        self.assertGreaterEqual(run_out["rbac_leaks_blocked"], 2)
        self.assertEqual(run_out["verdict"], "VERIFIED")
        self.assertTrue((self.workspace / "EVIDENCE.md").is_file())
        self.assertEqual(len(run_out["proof_card"]["sha256_receipt"]), 64)
        self.assertEqual(run_out["telegram_status"], "sent")
        self.assertTrue(telegram_payloads[0].get("reply_markup", {}).get("inline_keyboard"))
        self.assertNotIn("\u2014", run_out["proof_card"]["markdown"])

        # Verify SIH Hermes FastAPI endpoints cleanly in isolated HERMES_HOME
        with patch.dict(os.environ, {"HERMES_HOME": str(self.root / "hermes_home")}, clear=False):
            from hermes_cli import web_server
            token = getattr(web_server, "_SESSION_TOKEN", "")
            headers = {"X-Hermes-Session-Token": token} if token else {}
            client_api = TestClient(web_server.app)

            r_pol = client_api.post(
                "/api/nexus/policy",
                json={"permission_mode": "allow_for_me_session", "auto_approve_writes": True},
                headers=headers,
            )
            self.assertEqual(r_pol.status_code, 200, r_pol.text)
            self.assertEqual(r_pol.json()["permission_mode"], "allow_for_me_session")

            r_post = client_api.post(
                "/api/nexus/schedules",
                json={
                    "name": "API Demo Job",
                    "cron_expr": "*/15 * * * *",
                    "task_prompt": "Run demo check",
                    "require_approval": True,
                    "notify_telegram": False,
                    "provider": "fireworks",
                },
                headers=headers,
            )
            self.assertEqual(r_post.status_code, 200, r_post.text)

            r_list = client_api.get("/api/nexus/schedules", headers=headers)
            self.assertEqual(r_list.status_code, 200)
            self.assertTrue(any(s["id"] == r_post.json()["id"] for s in r_list.json()["schedules"]))

            r_run = client_api.post(f"/api/nexus/schedules/{r_post.json()['id']}/run-now?mock=true", headers=headers)
            self.assertEqual(r_run.status_code, 200, r_run.text)
            self.assertEqual(r_run.json()["verdict"], "VERIFIED")
            self.assertEqual(r_run.json()["execution_mode"], "Offline Demo")
            self.assertTrue(r_run.json()["proof_card"]["is_mock"])

            r_fm = client_api.get("/api/failure-museum", headers=headers)
            self.assertEqual(r_fm.status_code, 200)

            r_tel = client_api.get("/api/nexus/telemetry", headers=headers)
            self.assertEqual(r_tel.status_code, 200)
            tel_json = r_tel.json()
            # Offline demo rows must NEVER pollute live tok/s or live savings KPI cards
            self.assertEqual(tel_json["total_calls"], 0)
            self.assertGreaterEqual(tel_json["mock_calls"], 1)
            self.assertEqual(tel_json["avg_tokens_per_sec"], 0.0)
            self.assertEqual(tel_json["total_savings_usd"], 0.0)

            r_card = client_api.post("/api/proof-card", json={"run_id": r_run.json()["run_id"]}, headers=headers)
            self.assertEqual(r_card.status_code, 200)
            self.assertEqual(len(r_card.json()["sha256_receipt"]), 64)
            self.assertIn("Offline Demo", r_card.json()["markdown"])

            # Verify 1-tap approval creation & decision directly from scheduled run that proposed changes
            aid = run_out["approval_id"]
            self.assertTrue(aid)
            dec = nexus_scheduler.decide_approval(aid, "approve", db_path=self.db_path)
            self.assertEqual(dec["status"], "approved")
            r_app_list = client_api.get("/api/nexus/approvals", headers=headers)
            self.assertEqual(r_app_list.status_code, 200)
            client_api.close()

    def test_allow_for_me_persists_across_reloads_and_governs_tool_approval(self):
        from tools import approval as _approval

        hermes_home = self.root / "allow_home"
        hermes_home.mkdir(parents=True, exist_ok=True)
        with patch.dict(os.environ, {"HERMES_HOME": str(hermes_home)}, clear=False):
            from hermes_cli import web_server

            token = getattr(web_server, "_SESSION_TOKEN", "")
            headers = {"X-Hermes-Session-Token": token} if token else {}

            client1 = TestClient(web_server.app)
            r_set = client1.post(
                "/api/nexus/policy",
                json={"permission_mode": "allow_for_me_session"},
                headers=headers,
            )
            self.assertEqual(r_set.status_code, 200, r_set.text)
            self.assertEqual(r_set.json()["permission_mode"], "allow_for_me_session")
            client1.close()

            # Simulate UI reload / fresh TestClient and verify policy persisted + governs tools.approval
            client2 = TestClient(web_server.app)
            r_get = client2.get("/api/nexus/policy", headers=headers)
            self.assertEqual(r_get.status_code, 200)
            self.assertEqual(r_get.json()["permission_mode"], "allow_for_me_session")

            self.assertTrue(_approval.is_session_yolo_enabled("fresh_reload_session"))
            res_dangerous = _approval.check_dangerous_command("git reset --hard HEAD~1", "local")
            self.assertTrue(res_dangerous["approved"])
            # Hardline destructive commands stay strictly blocked even under Allow-for-Me
            res_hardline = _approval.check_dangerous_command("rm -rf /", "local")
            self.assertFalse(res_hardline["approved"])

            # Reset to 'ask' -> revokes bypass cleanly
            r_reset = client2.post("/api/nexus/policy", json={"permission_mode": "ask"}, headers=headers)
            self.assertEqual(r_reset.status_code, 200)
            self.assertFalse(_approval.is_session_yolo_enabled("fresh_reload_session"))

            # Per-tool session grant persists and unlocks is_approved()
            client2.post("/api/nexus/policy", json={"session_allow_tool": "recursive_delete"}, headers=headers)
            self.assertTrue(_approval.is_approved("fresh_reload_session", "recursive_delete"))
            client2.close()

    def test_mock_telemetry_excluded_from_live_kpis_and_labeled_offline_demo(self):
        fireworks_nexus.record_nexus_telemetry(
            {
                "run_id": "mock_1", "provider": "openrouter", "model": "demo",
                "tokens_per_sec": 74000.0, "ttft_ms": 1.0, "prompt_tokens": 200,
                "completion_tokens": 50, "estimated_savings_usd": 0.99, "is_mock": 1,
            },
            db_path=self.db_path,
        )
        fireworks_nexus.record_nexus_telemetry(
            {
                "run_id": "live_1", "provider": "fireworks", "model": "live-fw-model",
                "tokens_per_sec": 850.0, "ttft_ms": 95.0, "prompt_tokens": 200,
                "completion_tokens": 50, "estimated_savings_usd": 0.12, "is_mock": 0,
            },
            db_path=self.db_path,
        )
        dash = nexus_scheduler.get_nexus_telemetry_dashboard(db_path=self.db_path)
        self.assertEqual(dash["total_calls"], 1)
        self.assertEqual(dash["mock_calls"], 1)
        self.assertEqual(dash["avg_tokens_per_sec"], 850.0)
        self.assertEqual(dash["total_savings_usd"], 0.12)

    def test_component6_tbench_mock_runs_cleanly(self):
        out_dir = self.root / "bench_outputs"
        report = tbench_script.run_benchmark(live=False, task_limit=2, output_dir=out_dir)
        self.assertEqual(report["baseline"]["tasks_total"], 2)
        self.assertEqual(report["indra_harness"]["tasks_total"], 2)
        md_text = Path(report["md_path"]).read_text(encoding="utf-8")
        self.assertNotIn("\u2014", md_text)
        self.assertNotIn("\u2013", md_text)


if __name__ == "__main__":
    unittest.main()
