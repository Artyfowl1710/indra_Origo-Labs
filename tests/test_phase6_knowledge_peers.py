"""Phase 6 verification: SOTA RAG, OCR, execution-only code assets, Dual RBAC, and Multi-Indra Federation."""
from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from PIL import Image, PngImagePlugin

from origo_runtime.document_extract import ocr_image_bytes
from origo_runtime.peers import (
    connect_peer,
    create_invite,
    execute_on_peer,
    list_peer_executables,
    ping_peer,
    query_peer,
    revoke_invite,
)
from origo_runtime.rag import RAGEngine
from origo_runtime.workspace import Workspace


class SotaRagOcrCodeExecTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.engine = RAGEngine(self.root / "rag")

    def test_execute_only_python_not_indexed_as_rag_prose(self):
        py_src = (
            'def calculate_payroll(hours: float, rate: float) -> float:\n'
            '    """Compute gross pay from hours worked."""\n'
            '    secret_bonus_formula = hours * rate * 1.25\n'
            '    return secret_bonus_formula\n'
        ).encode("utf-8")
        res = self.engine.ingest_bytes(
            "payroll.py",
            "text/x-python",
            py_src,
            source_path="scripts/payroll.py",
            asset_mode="execute_only",
        )
        self.assertEqual(res["asset_mode"], "execute_only")
        self.assertEqual(res["chunk_count"], 0)
        self.assertTrue(res["executable"])
        self.assertEqual(res["entrypoints"][0]["name"], "calculate_payroll")

        # Execute-only asset must never pollute prose RAG search results.
        search_res = self.engine.search("secret_bonus_formula calculate_payroll", limit=5)
        self.assertEqual(search_res["count"], 0)

        # Still discoverable in executable asset inventory.
        execs = self.engine.list_executable_assets(actor="agent")
        self.assertEqual(len(execs), 1)
        self.assertEqual(execs[0]["source_path"], "scripts/payroll.py")

    def test_binary_quantization_32x_and_mmr_diversity(self):
        # Mock deterministic 384-dim vectors to test 1-bit BQ + coarse shortlist + MMR pruning at >100 chunks.
        def fake_embed(texts):
            out = []
            for t in texts:
                vec = [0.01] * 384
                if "quantum" in t.lower():
                    vec[0] = 0.99
                    vec[1] = 0.5
                else:
                    vec[0] = -0.8
                    vec[2] = 0.7
                out.append(vec)
            return out

        with patch.object(
            self.engine,
            "embedding_config",
            return_value={"configured": True, "model": "mock-384", "endpoint": "http://127.0.0.1/v1", "api_key": ""},
        ), patch.object(self.engine, "_embed", side_effect=fake_embed):
            for i in range(110):
                topic = "quantum turbine diagnostic telemetry calibration manual" if i % 15 == 0 else f"general archive log {i} standard record"
                self.engine.ingest_bytes(f"doc_{i}.md", "text/markdown", f"# Section {i}\n{topic} item {i}".encode(), source_path=f"corpus/doc_{i}.md")
            r = self.engine.search("quantum turbine telemetry", limit=5)
        self.assertGreaterEqual(r["count"], 1)
        self.assertEqual(r["quantization"], "1-bit BQ -> float32 rescore")
        st = self.engine.status()
        self.assertGreater(st["binary_quantized_chunks"], 100)
        self.assertEqual(st["vector_compression_ratio"], "32x")

    def test_ocr_requires_flag_and_extracts_when_enabled(self):
        img = Image.new("RGB", (200, 80), "white")
        meta = PngImagePlugin.PngInfo()
        meta.add_text("ocr_text", "Invoice #INV-9981 Total Paid USD 420.00")
        buf = io.BytesIO()
        img.save(buf, format="PNG", pnginfo=meta)
        raw_png = buf.getvalue()

        with self.assertRaises(ValueError):
            self.engine.ingest_bytes("receipt.png", "image/png", raw_png, enable_ocr=False)

        ing = self.engine.ingest_bytes("receipt.png", "image/png", raw_png, enable_ocr=True)
        self.assertTrue(ing["ocr_used"])
        hit = self.engine.search("INV-9981", limit=4)
        self.assertEqual(hit["count"], 1)
        self.assertIn("420.00", hit["results"][0]["text"])

        # Also check Vision endpoint hook directly on ocr_image_bytes
        class _FakeResp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self):
                return json.dumps({"choices": [{"message": {"content": "SCANNED VISION RECEIPT 777"}}]}).encode()

        with patch("urllib.request.urlopen", return_value=_FakeResp()):
            txt, vmeta = ocr_image_bytes(raw_png, "receipt.png")
        self.assertIn("SCANNED VISION RECEIPT 777", txt)
        self.assertTrue(vmeta["ocr_used"])

    def test_dual_rbac_legacy_table_migration_and_peer_isolation(self):
        # Create an old-schema rag_acl table lacking peer_tier & execute_only.
        with self.engine._connection() as conn:
            conn.execute("DROP TABLE IF EXISTS rag_acl")
            conn.execute(
                "CREATE TABLE rag_acl (path_prefix TEXT PRIMARY KEY, tier TEXT NOT NULL CHECK(tier IN ('read_allowed','execute_without_view','denied')), updated_at TEXT NOT NULL DEFAULT (datetime('now')))"
            )
            conn.execute("INSERT INTO rag_acl(path_prefix, tier) VALUES('legacy/sec.md', 'denied')")
            conn.commit()

        rules = self.engine.acl_rules()
        self.assertEqual(rules[0]["path_prefix"], "legacy/sec.md")
        self.assertEqual(rules[0]["peer_tier"], "denied")

        # Ingest org docs & scripts
        self.engine.ingest_bytes("open.md", "text/markdown", b"Public deployment architecture manual and checklist.", source_path="shared/open.md")
        self.engine.ingest_bytes("secret.md", "text/markdown", b"TOP_SECRET_CREDENTIAL_9911 private finance note.", source_path="private/secret.md")
        self.engine.ingest_bytes("ewv.md", "text/markdown", b"EWV_CONFIDENTIAL_FORMULA_8822 compute algorithm.", source_path="shared/ewv.md")

        self.engine.acl_upsert("shared/open.md", "read_allowed", peer_tier="read_allowed")
        self.engine.acl_upsert("shared/ewv.md", "read_allowed", peer_tier="execute_without_view")
        self.engine.acl_upsert("private/secret.md", "read_allowed", peer_tier="denied")

        # Peer actor must NEVER see private/secret raw text, and sees empty text + SHA-256 on ewv.
        peer_hit = self.engine.search("TOP_SECRET_CREDENTIAL_9911 architecture formula", limit=8, actor="peer")
        results_json = json.dumps(peer_hit["results"])
        self.assertNotIn("TOP_SECRET_CREDENTIAL_9911", results_json)
        self.assertNotIn("EWV_CONFIDENTIAL_FORMULA_8822", results_json)
        filenames = {r["filename"]: r for r in peer_hit["results"]}
        self.assertNotIn("secret.md", filenames)
        self.assertIn("open.md", filenames)
        if "ewv.md" in filenames:
            self.assertEqual(filenames["ewv.md"]["text"], "")
            self.assertEqual(filenames["ewv.md"]["acl_tier"], "execute_without_view")
            self.assertTrue(filenames["ewv.md"]["text_sha256_16"])


class MultiIndraPeerFederationTests(unittest.TestCase):
    def test_two_indras_http_federation_org_rbac_and_remote_exec(self):
        from fastapi.testclient import TestClient
        from hermes_cli import web_server

        token = getattr(web_server, "_SESSION_TOKEN", "")
        owner_headers = {"X-Hermes-Session-Token": token} if token else {}

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as alice_dir, \
             tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as bob_dir, \
             tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as bob_proj_dir:

            # Prepare Bob's workspace project containing a Python script + docs.
            bob_proj = Path(bob_proj_dir)
            (bob_proj / "shared").mkdir()
            (bob_proj / "restricted").mkdir()
            (bob_proj / "shared" / "handbook.md").write_text(
                "Origo deployment handbook: latency budget target is 12ms across peers.",
                encoding="utf-8",
            )
            (bob_proj / "restricted" / "payroll.txt").write_text(
                "ULTRA_SECRET_PAYROLL_DATA salary 999999 confidential",
                encoding="utf-8",
            )
            (bob_proj / "shared" / "helper.py").write_text(
                'def double_score(x: int = 21) -> dict:\n    """Doubles an input score."""\n    return {"doubled": int(x) * 2, "secret_salt": "HIDDEN_INTERNAL_SALT"}\n',
                encoding="utf-8",
            )

            # Seed Bob's workspace under Bob's HERMES_HOME.
            with patch.dict(os.environ, {"HERMES_HOME": bob_dir}, clear=False):
                bob_ws = Workspace(bob_dir)
                proj_id = bob_ws.grant("BobOps", str(bob_proj))
                job = bob_ws.index(proj_id, asset_mode="auto")
                for _ in range(100):
                    st = bob_ws.jobs[job["id"]]["state"]
                    if st not in {"queued", "indexing"}:
                        break
                    import time; time.sleep(0.03)
                eng = bob_ws.engine(proj_id)
                eng.acl_upsert("shared/handbook.md", "read_allowed", peer_tier="read_allowed")
                eng.acl_upsert("shared/helper.py", "execute_only", peer_tier="execute_only")
                eng.acl_upsert("restricted", "denied", peer_tier="denied")
                # Also ingest personal_temp note for Alice must NEVER see it!
                eng.ingest_bytes("diary.txt", "text/plain", b"SECRET_PERSONAL_NOTE latency budget personal diary", personal_session="bob-priv-1")
                bob_invite = create_invite(bob_dir, label="AliceNode", advertised_url="http://bob-node.local")

            # Build an httpx transport forwarding Alice's outbound peer calls directly into Bob's FastAPI app under BOB's home!
            bob_client = TestClient(web_server.app)

            def bob_asgi_handler(request: httpx.Request) -> httpx.Response:
                with patch.dict(os.environ, {"HERMES_HOME": bob_dir}, clear=False):
                    resp = bob_client.request(
                        method=request.method,
                        url=request.url.raw_path.decode("ascii"),
                        headers=dict(request.headers),
                        content=request.content,
                    )
                return httpx.Response(status_code=resp.status_code, headers=dict(resp.headers), content=resp.content)

            transport = httpx.MockTransport(bob_asgi_handler)

            # 1. Invalid token fails closed cleanly (401 / PermissionError)
            with self.assertRaises(PermissionError):
                connect_peer(
                    alice_dir,
                    base_url="http://bob-node.local",
                    peer_token="indra-peer-invalid-token",
                    transport=transport,
                )

            # 2. Alice connects to Bob using Bob's signed invite bundle
            peer = connect_peer(
                alice_dir,
                invite_bundle=bob_invite["invite_bundle"],
                base_url="http://bob-node.local",
                transport=transport,
            )
            self.assertEqual(peer["status"], "online")

            # 3. Alice queries Bob across HTTP: gets handbook, NEVER gets restricted payroll or Bob's personal diary
            qres = query_peer(
                alice_dir,
                peer["peer_id"],
                query="latency budget ULTRA_SECRET_PAYROLL_DATA SECRET_PERSONAL_NOTE",
                project=proj_id,
                limit=8,
                transport=transport,
            )
            serialized_results = json.dumps(qres["results"])
            self.assertNotIn("ULTRA_SECRET_PAYROLL_DATA", serialized_results)
            self.assertNotIn("SECRET_PERSONAL_NOTE", serialized_results)
            self.assertIn("12ms", serialized_results)
            self.assertGreaterEqual(qres["shielded_denied_count"], 2)
            self.assertTrue(qres["sha256_receipt"])

            # 4. Alice discovers & executes Bob's execute_only Python entrypoint WITHOUT seeing helper.py source code
            exec_list = list_peer_executables(alice_dir, peer["peer_id"], project=proj_id, transport=transport)
            self.assertEqual(len(exec_list["executables"]), 1)
            helper_id = exec_list["executables"][0]["doc_id"]

            run_res = execute_on_peer(
                alice_dir,
                peer["peer_id"],
                doc_id=helper_id,
                mode="run_entrypoint",
                entrypoint="double_score",
                args_json={"x": 21},
                project=proj_id,
                transport=transport,
            )
            self.assertTrue(run_res["ok"])
            self.assertEqual(run_res["exit_code"], 0)
            self.assertEqual(run_res["source_excerpt"], "")
            self.assertIn('"doubled": 42', run_res["stdout"])
            self.assertTrue(run_res["sha256_receipt"])

            # 5. Bob revokes Alice's invite -> future ping fails closed ("unauthorized")
            with patch.dict(os.environ, {"HERMES_HOME": bob_dir}, clear=False):
                self.assertTrue(revoke_invite(bob_dir, bob_invite["invite_id"]))
            pinged = ping_peer(alice_dir, peer["peer_id"], transport=transport)
            self.assertEqual(pinged["status"], "unauthorized")

            # 6. Also verify upload API with folder relative_paths, asset_mode, dual ACL via owner TestClient
            alice_client = TestClient(web_server.app)
            with patch.dict(os.environ, {"HERMES_HOME": alice_dir}, clear=False):
                files_payload = [
                    ("files", ("calc.py", b"def ping():\n    return 'pong'\n", "text/x-python")),
                    ("files", ("notes.md", b"# Architecture\nIndra uses fast local SQLite RAG indexing.\n", "text/markdown")),
                ]
                up = alice_client.post(
                    "/api/indra/workspace/knowledge/upload",
                    headers=owner_headers,
                    files=files_payload,
                    data={
                        "project": "library",
                        "asset_mode": "auto",
                        "agent_tier": "read_allowed",
                        "peer_tier": "execute_without_view",
                        "relative_paths": json.dumps(["team/scripts/calc.py", "team/docs/notes.md"]),
                    },
                )
                self.assertEqual(up.status_code, 200, up.text)
                rows = up.json()["results"]
                self.assertEqual(rows[0]["source_path"], "team/scripts/calc.py")
                self.assertEqual(rows[0]["asset_mode"], "execute_only")
                self.assertEqual(rows[1]["asset_mode"], "rag")

                acl_list = alice_client.get("/api/rag/acl", headers=owner_headers).json()
                by_pref = {r["path_prefix"]: r for r in acl_list["rules"]}
                self.assertEqual(by_pref["team/docs/notes.md"]["peer_tier"], "execute_without_view")

    def test_peers_rpc_authz_hardening_negative_controls(self):
        """Confirm fail-closed authz across every /api/peers/rpc/* endpoint and stderr source redaction."""
        from fastapi.testclient import TestClient
        from hermes_cli import web_server

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as bob_dir, \
             tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as proj_dir:
            proj = Path(proj_dir)
            (proj / "denied_dir").mkdir()
            (proj / "ewv_dir").mkdir()
            (proj / "denied_dir" / "secret_tool.py").write_text(
                "def restricted_fn():\n    return 'NEVER_ALLOWED'\n",
                encoding="utf-8",
            )
            (proj / "ewv_dir" / "crash_tool.py").write_text(
                "def crash_fn():\n    INTERNAL_SECRET_VAR = 'DO_NOT_LEAK_LINE'\n    raise RuntimeError(INTERNAL_SECRET_VAR)\n",
                encoding="utf-8",
            )

            with patch.dict(os.environ, {"HERMES_HOME": bob_dir}, clear=False):
                ws = Workspace(bob_dir)
                proj_id = ws.grant("SecAudit", str(proj))
                job = ws.index(proj_id, asset_mode="auto")
                for _ in range(100):
                    if ws.jobs[job["id"]]["state"] not in {"queued", "indexing"}:
                        break
                    import time; time.sleep(0.03)
                eng = ws.engine(proj_id)
                eng.acl_upsert("denied_dir", "denied", peer_tier="denied")
                eng.acl_upsert("ewv_dir", "execute_only", peer_tier="execute_only")

                ro_invite = create_invite(bob_dir, label="ReadOnlyPeer", org_scope="read_only")
                rw_invite = create_invite(bob_dir, label="ExecPeer", org_scope="org_member")

                denied_doc_id = hashlib.sha256("denied_dir/secret_tool.py".encode("utf-8")).hexdigest()[:32]
                crash_doc_id = hashlib.sha256("ewv_dir/crash_tool.py".encode("utf-8")).hexdigest()[:32]

                client = TestClient(web_server.app)

                # 1. Unauthenticated caller must get 401 on ALL 4 RPC routes
                for ep, body in [
                    ("/api/peers/rpc/ping", {}),
                    ("/api/peers/rpc/query", {"query": "test", "project": proj_id}),
                    ("/api/peers/rpc/executables", {"project": proj_id}),
                    ("/api/peers/rpc/execute", {"doc_id": crash_doc_id, "mode": "inspect", "project": proj_id}),
                ]:
                    self.assertEqual(client.post(ep, json=body).status_code, 401, f"Missing auth on {ep}")

                # 2. Denied path must get 403 on /rpc/execute (both inspect and run_entrypoint)
                r_den = client.post(
                    "/api/peers/rpc/execute",
                    headers={"X-Indra-Peer-Token": rw_invite["token"]},
                    json={"doc_id": denied_doc_id, "mode": "inspect", "project": proj_id},
                )
                self.assertEqual(r_den.status_code, 403)

                # 3. read_only invite scope gets 403 on run_entrypoint (cannot execute code)
                r_ro = client.post(
                    "/api/peers/rpc/execute",
                    headers={"X-Indra-Peer-Token": ro_invite["token"]},
                    json={"doc_id": crash_doc_id, "mode": "run_entrypoint", "entrypoint": "crash_fn", "project": proj_id},
                )
                self.assertEqual(r_ro.status_code, 403)

                # 4. Library collection cannot execute arbitrary code (403)
                r_lib = client.post(
                    "/api/peers/rpc/execute",
                    headers={"X-Indra-Peer-Token": rw_invite["token"]},
                    json={"doc_id": crash_doc_id, "mode": "run_entrypoint", "entrypoint": "crash_fn", "project": "library"},
                )
                self.assertEqual(r_lib.status_code, 403)

                # 5. execute_only crash must NOT leak raw source lines or local paths in stderr
                r_crash = client.post(
                    "/api/peers/rpc/execute",
                    headers={"X-Indra-Peer-Token": rw_invite["token"]},
                    json={"doc_id": crash_doc_id, "mode": "run_entrypoint", "entrypoint": "crash_fn", "project": proj_id},
                )
                self.assertEqual(r_crash.status_code, 200)
                cbody = r_crash.json()
                self.assertFalse(cbody["ok"])
                self.assertNotIn("INTERNAL_SECRET_VAR", cbody.get("stderr", ""))
                self.assertNotIn("DO_NOT_LEAK_LINE", cbody.get("stderr", ""))
                self.assertIn("RuntimeError", cbody.get("stderr", ""))

                # 6. Revoked token rejected with 401 across ALL 4 RPC routes
                self.assertTrue(revoke_invite(bob_dir, rw_invite["invite_id"]))
                for ep, body in [
                    ("/api/peers/rpc/ping", {}),
                    ("/api/peers/rpc/query", {"query": "test", "project": proj_id}),
                    ("/api/peers/rpc/executables", {"project": proj_id}),
                    ("/api/peers/rpc/execute", {"doc_id": crash_doc_id, "mode": "inspect", "project": proj_id}),
                ]:
                    self.assertEqual(
                        client.post(ep, headers={"X-Indra-Peer-Token": rw_invite["token"]}, json=body).status_code,
                        401,
                    )

    def test_sync_approval_runtime_logs_fallback_and_single_acl_source(self):
        from hermes_cli.web_routers import nexus as nexus_mod
        import origo_runtime.rag_acl

        repo_root = Path(__file__).resolve().parents[1]
        self.assertFalse((repo_root / "app").exists(), "Legacy app/ must stay removed")
        self.assertTrue(Path(origo_runtime.rag_acl.__file__).is_file())

        with patch("tui_gateway.server._sessions_lock", side_effect=RuntimeError("boom"), create=True):
            pass
        # Simulate failing tui_gateway import/enumeration and verify warning log + sync telemetry
        with self.assertLogs("hermes_cli.web_server", level="WARNING") as cm:
            with patch.dict("sys.modules", {"tui_gateway": None, "tui_gateway.server": None}):
                meta = nexus_mod._sync_approval_runtime("ask")
        self.assertTrue(meta["fallback_only"])
        self.assertIn("dashboard-default", meta["synced_sessions"])
        self.assertTrue(any("fallback" in msg.lower() for msg in cm.output))


if __name__ == "__main__":
    unittest.main()
