import asyncio
import concurrent.futures
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from hermes_cli import vscode_bridge_store as store_mod
from hermes_cli import web_server
from plugins.vscode_bridge import get_context, open_file, propose_diff


class VSCodeBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.ws_dir = self.root / "workspace"
        self.ws_dir.mkdir()

    def test_sanitize_context_bounds_and_invalid_payloads(self):
        with self.assertRaises(ValueError):
            store_mod.sanitize_context_payload("not-a-dict")

        payload = {
            "workspace_folders": [str(self.ws_dir)],
            "open_files": [f"/tmp/f{i}.py" for i in range(store_mod.MAX_OPEN_FILES + 25)],
            "active_file": {
                "path": str(self.ws_dir / "main.py"),
                "language": "python",
                "line": 0,
                "column": -5,
                "selection_text": "x" * (store_mod.MAX_SELECTION_CHARS + 500),
            },
            "diagnostics": [
                {"file": "main.py", "line": 3, "severity": "error", "message": f"err {i}"}
                for i in range(store_mod.MAX_DIAGNOSTICS + 30)
            ],
        }
        cleaned = store_mod.sanitize_context_payload(payload)
        self.assertEqual(len(cleaned["open_files"]), store_mod.MAX_OPEN_FILES)
        self.assertEqual(len(cleaned["diagnostics"]), store_mod.MAX_DIAGNOSTICS)
        self.assertTrue(cleaned["diagnostics_truncated"])
        self.assertEqual(cleaned["active_file"]["line"], 1)
        self.assertEqual(cleaned["active_file"]["column"], 1)
        self.assertEqual(len(cleaned["active_file"]["selection_text"]), store_mod.MAX_SELECTION_CHARS)

    def test_validate_editor_file_path_blocks_traversal_and_secrets(self):
        valid = store_mod.validate_editor_file_path("src/app.ts", workspace_folders=[str(self.ws_dir)])
        self.assertEqual(Path(valid), (self.ws_dir / "src" / "app.ts").resolve())

        for blocked in ("../outside.py", ".env", ".env.local", "auth.json", ".git/config", "bad\x00file.py"):
            with self.assertRaises((PermissionError, ValueError)):
                store_mod.validate_editor_file_path(blocked, workspace_folders=[str(self.ws_dir)])

    def test_store_concurrency_and_command_roundtrip(self):
        bridge = store_mod.VSCodeBridgeStore()

        def worker(i: int):
            bridge.update_context(
                {
                    "workspace_folders": [str(self.ws_dir)],
                    "open_files": [str(self.ws_dir / f"f{i}.py")],
                    "diagnostics": [{"file": f"f{i}.py", "line": i + 1, "severity": "warning", "message": "warn"}],
                }
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(worker, range(24)))

        snap = bridge.get_context()
        self.assertEqual(snap["workspace_folders"], [str(self.ws_dir)])
        self.assertEqual(len(snap["diagnostics"]), 1)

        loop = asyncio.new_event_loop()
        queue = asyncio.Queue()
        client_id = bridge.register_client(loop, queue, extension_version="0.1.0")
        try:
            def responder():
                frame = loop.run_until_complete(asyncio.wait_for(queue.get(), timeout=2.0))
                bridge.resolve_command(frame["command_id"], {"ok": True, "accepted": True})

            thread = threading.Thread(target=responder, daemon=True)
            thread.start()
            res = bridge.send_command_sync(
                "diff.propose",
                {"path": str(self.ws_dir / "main.py"), "new_content": "print(1)\n"},
                timeout=5.0,
            )
            thread.join(timeout=2.0)
            self.assertTrue(res["connected"])
            self.assertTrue(res["accepted"])
        finally:
            bridge.unregister_client(client_id)
            loop.close()

    def test_plugin_tools_degrade_when_offline_and_enforce_paths(self):
        fresh = store_mod.VSCodeBridgeStore()
        with patch("plugins.vscode_bridge.get_vscode_bridge_store", return_value=fresh):
            offline = json.loads(get_context({}))
            self.assertFalse(offline["connected"])

            loop = asyncio.new_event_loop()
            cid = fresh.register_client(loop, asyncio.Queue())
            try:
                fresh.update_context({"workspace_folders": [str(self.ws_dir)]}, client_id=cid)
                bad_open = json.loads(open_file({"path": "../secret.txt"}))
                self.assertFalse(bad_open["ok"])
                bad_diff = json.loads(propose_diff({"path": ".env", "new_content": "SECRET=1"}))
                self.assertFalse(bad_diff["ok"])
            finally:
                fresh.unregister_client(cid)
                loop.close()

    def test_runtime_descriptor_loopback_only_and_cleanup(self):
        fake_home = self.root / "profile"
        alt_home = self.root / "user-home"
        with patch.object(Path, "home", return_value=alt_home):
            store_mod.write_vscode_runtime_file(
                host="0.0.0.0", port=4700, session_token="tok", hermes_home=fake_home, auth_required=False
            )
            self.assertFalse((fake_home / "vscode-runtime.json").exists())

            store_mod.write_vscode_runtime_file(
                host="127.0.0.1", port=4700, session_token="tok", hermes_home=fake_home, auth_required=True
            )
            self.assertFalse((fake_home / "vscode-runtime.json").exists())

            store_mod.write_vscode_runtime_file(
                host="127.0.0.1", port=4700, session_token="tok", hermes_home=fake_home, auth_required=False
            )
            self.assertTrue((fake_home / "vscode-runtime.json").is_file())
            self.assertTrue((alt_home / ".indra" / "vscode-runtime.json").is_file())

            store_mod.remove_vscode_runtime_file(fake_home)
            self.assertFalse((fake_home / "vscode-runtime.json").exists())
            self.assertFalse((alt_home / ".indra" / "vscode-runtime.json").exists())

    def test_http_endpoints_auth_missing_cli_and_invalid_json(self):
        client = TestClient(web_server.app)
        token = web_server._SESSION_TOKEN
        headers = {"X-Hermes-Session-Token": token}

        unauth = client.get("/api/vscode/status")
        self.assertEqual(unauth.status_code, 401)

        with patch("hermes_cli.web_routers.vscode_bridge.find_vscode_cli", return_value=None):
            status_res = client.get("/api/vscode/status", headers=headers)
            self.assertEqual(status_res.status_code, 200)
            self.assertFalse(status_res.json()["cli_available"])
            # A source checkout may not have built the optional VSIX yet.
            self.assertIsInstance(status_res.json()["vsix_available"], bool)

            install_res = client.post("/api/vscode/install", headers=headers)
            self.assertEqual(install_res.status_code, 400)

        bad_json = client.post(
            "/api/vscode/context",
            content=b"{not-json",
            headers={**headers, "Content-Type": "application/json"},
        )
        self.assertEqual(bad_json.status_code, 400)

    def test_web_server_publish_vscode_runtime_import_contract(self):
        fake_home = self.root / "web-home"
        alt_home = self.root / "user-alt-home"
        with (
            patch.object(Path, "home", return_value=alt_home),
            patch.dict(os.environ, {"HERMES_HOME": str(fake_home)}),
        ):
            from hermes_cli.config import get_hermes_home

            store_mod.write_vscode_runtime_file(
                host="127.0.0.1",
                port=52371,
                session_token=web_server._SESSION_TOKEN,
                hermes_home=Path(get_hermes_home()),
                auth_required=False,
            )
            self.assertTrue((fake_home / "vscode-runtime.json").is_file())
            self.assertTrue((alt_home / ".indra" / "vscode-runtime.json").is_file())
            store_mod.remove_vscode_runtime_file(Path(get_hermes_home()))
            self.assertFalse((fake_home / "vscode-runtime.json").exists())

    def test_gateway_write_json_fans_out_to_all_live_viewers(self):
        from tui_gateway import server as gw_server

        class _Transport:
            def __init__(self):
                self.frames = []
                self.closed = False

            def write(self, frame):
                self.frames.append(frame)
                return True

        t_desktop = _Transport()
        t_vscode = _Transport()
        sid = "test-fanout-session"
        session = {
            "session_key": "sk-fanout",
            "transport": t_desktop,
            "viewers": {t_desktop: 1.0},
            "history_lock": threading.Lock(),
        }
        with gw_server._sessions_lock:
            gw_server._sessions[sid] = session
        try:
            with session["history_lock"]:
                gw_server._attach_session_viewer(session, t_vscode)
            gw_server._emit("message.delta", sid, {"text": "streamed-ok"})
            self.assertTrue(any(f.get("params", {}).get("type") == "message.delta" for f in t_desktop.frames))
            self.assertTrue(any(f.get("params", {}).get("type") == "message.delta" for f in t_vscode.frames))

            gw_server._emit_to_other_viewers(
                sid, session, "message.user", {"text": "from-vsc"}, exclude_transport=t_vscode
            )
            desktop_users = [f for f in t_desktop.frames if f.get("params", {}).get("type") == "message.user"]
            vsc_users = [f for f in t_vscode.frames if f.get("params", {}).get("type") == "message.user"]
            self.assertEqual(len(desktop_users), 1)
            self.assertEqual(len(vsc_users), 0)
        finally:
            with gw_server._sessions_lock:
                gw_server._sessions.pop(sid, None)

    def test_sessions_api_segregates_by_workspace_root_and_library_only(self):
        from hermes_state import SessionDB
        from origo_runtime.workspace import Workspace

        fake_home = self.root / "seg-home"
        proj_a = self.root / "ProjectAlpha"
        proj_b = self.root / "ProjectBeta"
        other_dir = self.root / "Scratch"
        proj_a.mkdir()
        proj_b.mkdir()
        other_dir.mkdir()

        ws = Workspace(fake_home)
        ws.grant("Alpha", str(proj_a))
        ws.grant("Beta", str(proj_b))

        db = SessionDB(db_path=fake_home / "state.db")
        try:
            db.create_session("s-alpha", source="dashboard", cwd=str(proj_a))
            db.create_session("s-alpha-wt", source="dashboard", cwd=str(fake_home / "wt1"), git_repo_root=str(proj_a))
            db.create_session("s-beta", source="dashboard", cwd=str(proj_b))
            db.create_session("s-lib", source="dashboard", cwd=str(other_dir))
        finally:
            db.close()

        client = TestClient(web_server.app)
        headers = {"X-Hermes-Session-Token": web_server._SESSION_TOKEN}
        with patch.dict(os.environ, {"HERMES_HOME": str(fake_home)}):
            query_root = str(proj_a).lower() if os.name == "nt" else str(proj_a)
            res_a = client.get("/api/sessions", params={"workspace_root": query_root}, headers=headers)
            self.assertEqual(res_a.status_code, 200)
            ids_a = {row["id"] for row in res_a.json()["sessions"]}
            self.assertEqual(ids_a, {"s-alpha", "s-alpha-wt"})
            self.assertEqual(res_a.json()["total"], 2)

            res_lib = client.get("/api/sessions", params={"library_only": "1"}, headers=headers)
            self.assertEqual(res_lib.status_code, 200)
            ids_lib = {row["id"] for row in res_lib.json()["sessions"]}
            self.assertEqual(ids_lib, {"s-lib"})
            self.assertEqual(res_lib.json()["total"], 1)

    def test_make_agent_enables_tools_for_granted_direct_project_and_rejects_revoked(self):
        from origo_runtime.workspace import Workspace
        from tui_gateway import server as gw_server

        fake_home = self.root / "agent-home"
        proj = self.root / "GrantedApp"
        ungranted = self.root / "RevokedApp"
        proj.mkdir()
        ungranted.mkdir()

        ws = Workspace(fake_home)
        ws.grant("GrantedApp", str(proj))

        captured = {}

        class _FakeAgent:
            def __init__(self, **kwargs):
                captured.update(kwargs)

        with (
            patch.dict(os.environ, {"HERMES_HOME": str(fake_home)}),
            patch("run_agent.AIAgent", side_effect=_FakeAgent),
            patch.object(gw_server, "_load_cfg", return_value={}),
            patch.object(gw_server, "_startup_system_prompt", return_value=""),
            patch.object(gw_server, "_resolve_agent_model_runtime", return_value=("test-model", {"provider": "local"})),
            patch.object(gw_server, "_load_provider_routing", return_value={}),
            patch.object(gw_server, "_resolve_agent_platform", return_value="dashboard"),
            patch.object(gw_server, "_load_enabled_toolsets", return_value=["terminal", "file"]),
            patch.object(gw_server, "_cfg_max_turns", return_value=32),
            patch.object(gw_server, "_load_reasoning_config", return_value=None),
            patch.object(gw_server, "_load_service_tier", return_value=None),
            patch.object(gw_server, "_load_fallback_model", return_value=None),
            patch.object(gw_server, "_get_db", return_value=None),
            patch.object(gw_server, "_agent_cbs", return_value={}),
        ):
            sid = "direct-ok"
            with gw_server._sessions_lock:
                gw_server._sessions[sid] = {
                    "cwd": str(proj),
                    "explicit_cwd": True,
                    "source": "dashboard",
                    "profile_home": str(fake_home),
                    "workspace_mode": "",
                }
            try:
                gw_server._make_agent(sid, "sk-direct", platform_override="dashboard")
                self.assertEqual(captured.get("enabled_toolsets"), ["terminal", "file", "browser"])
                self.assertIn("directly in the granted project folder", captured.get("ephemeral_system_prompt", ""))
            finally:
                with gw_server._sessions_lock:
                    gw_server._sessions.pop(sid, None)

            sid_revoked = "direct-revoked"
            with gw_server._sessions_lock:
                gw_server._sessions[sid_revoked] = {
                    "cwd": str(ungranted),
                    "explicit_cwd": True,
                    "source": "dashboard",
                    "profile_home": str(fake_home),
                    "workspace_mode": "direct",
                }
            try:
                with self.assertRaises(PermissionError):
                    gw_server._make_agent(sid_revoked, "sk-revoked", platform_override="dashboard")
            finally:
                with gw_server._sessions_lock:
                    gw_server._sessions.pop(sid_revoked, None)

    def test_file_tools_queue_non_blocking_batch_diff_review_and_resolve(self):
        from tools.environments.local import _bash_starts, _find_bash

        try:
            bash = _find_bash()
        except RuntimeError as exc:
            self.skipTest(f"Git Bash unavailable: {exc}")
        if not _bash_starts(bash):
            self.skipTest("Git Bash cannot initialize on this Windows host")

        from tools.file_tools import patch_tool, write_file_tool

        bridge = store_mod.VSCodeBridgeStore()
        loop = asyncio.new_event_loop()
        queue = asyncio.Queue()
        client_id = bridge.register_client(loop, queue)
        bridge.update_context({"workspace_folders": [str(self.ws_dir)]}, client_id=client_id)

        try:
            with (
                patch("hermes_cli.vscode_bridge_store.get_vscode_bridge_store", return_value=bridge),
                patch("hermes_cli.web_routers.vscode_bridge.get_vscode_bridge_store", return_value=bridge),
            ):
                existing = self.ws_dir / "existing.py"
                existing.write_text("line = 'v1'\n", encoding="utf-8")
                created = self.ws_dir / "created.py"
                outside = self.root / "worktree_other" / "outside.py"
                outside.parent.mkdir()

                # Both edits execute immediately without halting on VS Code prompts.
                patch_res = json.loads(
                    patch_tool(mode="replace", path=str(existing), old_string="v1", new_string="v2")
                )
                self.assertNotIn("error", patch_res)
                patch_res2 = json.loads(
                    patch_tool(mode="replace", path=str(existing), old_string="v2", new_string="v3")
                )
                self.assertNotIn("error", patch_res2)
                write_res = json.loads(write_file_tool(str(created), "new_file = True\n"))
                self.assertNotIn("error", write_res)
                out_res = json.loads(write_file_tool(str(outside), "x = 1\n"))
                self.assertNotIn("error", out_res)

                changes = bridge.get_review_changes()
                self.assertEqual(len(changes), 2)
                by_name = {c["file_name"]: c for c in changes}
                # Baseline stays at v1 even after multiple patches in the turn.
                self.assertFalse(by_name["existing.py"]["is_new_file"])
                self.assertEqual(by_name["existing.py"]["original_content"], "line = 'v1'\n")
                self.assertEqual(by_name["existing.py"]["new_content"], "line = 'v3'\n")
                self.assertTrue(by_name["created.py"]["is_new_file"])
                self.assertEqual(by_name["created.py"]["original_content"], "")

                client = TestClient(web_server.app)
                headers = {"X-Hermes-Session-Token": web_server._SESSION_TOKEN}
                list_res = client.get("/api/vscode/diff-changes", headers=headers)
                self.assertEqual(list_res.status_code, 200)
                self.assertEqual(len(list_res.json()["changes"]), 2)

                bad_action = client.post(
                    "/api/vscode/diff-resolve",
                    json={"action": "unknown"},
                    headers=headers,
                )
                self.assertEqual(bad_action.status_code, 400)

                # Reject created.py -> removes newly created file; existing.py remains for accept.
                rej_one = client.post(
                    "/api/vscode/diff-resolve",
                    json={"action": "reject", "path": str(created)},
                    headers=headers,
                )
                self.assertEqual(rej_one.status_code, 200)
                self.assertFalse(created.exists())
                self.assertEqual(len(bridge.get_review_changes()), 1)

                # Reject existing.py -> restores original v1 content cleanly.
                rej_existing = bridge.resolve_review_change("reject", str(existing))
                self.assertEqual(len(rej_existing["changes"]), 0)
                self.assertEqual(existing.read_text(encoding="utf-8"), "line = 'v1'\n")

                # Re-edit both files then test accept_all keeps both on disk.
                patch_tool(mode="replace", path=str(existing), old_string="v1", new_string="v4")
                write_file_tool(str(created), "kept = True\n")
                acc_all = bridge.resolve_review_change("accept_all")
                self.assertEqual(acc_all["changes"], [])
                self.assertEqual(existing.read_text(encoding="utf-8"), "line = 'v4'\n")
                self.assertEqual(created.read_text(encoding="utf-8"), "kept = True\n")
        finally:
            bridge.unregister_client(client_id)
            loop.close()

    def test_multi_window_client_routing_and_timeout_cancel_and_generic_cli_discovery(self):
        from hermes_cli.web_routers import vscode_bridge as vb_router

        bridge = store_mod.VSCodeBridgeStore()
        loop = asyncio.new_event_loop()
        q_alpha = asyncio.Queue()
        q_beta = asyncio.Queue()
        ws_alpha = self.root / "AlphaProject"
        ws_beta = self.root / "BetaProject"
        ws_alpha.mkdir()
        ws_beta.mkdir()

        cid_alpha = bridge.register_client(loop, q_alpha, extension_version="0.1.0")
        cid_beta = bridge.register_client(loop, q_beta, extension_version="0.1.0")
        bridge.update_context({"workspace_folders": [str(ws_alpha)]}, client_id=cid_alpha)
        bridge.update_context({"workspace_folders": [str(ws_beta)]}, client_id=cid_beta)

        try:
            # Active client is Beta, yet command targeting Alpha must route to Alpha!
            def answer_alpha():
                cmd = loop.run_until_complete(asyncio.wait_for(q_alpha.get(), timeout=2.0))
                bridge.resolve_command(cmd["command_id"], {"ok": True, "accepted": True, "path": cmd["payload"]["path"]})

            t = threading.Thread(target=answer_alpha, daemon=True)
            t.start()
            res = bridge.send_command_sync(
                "diff.propose",
                {"path": str(ws_alpha / "index.html"), "new_content": "<h1>hi</h1>"},
                timeout=3.0,
            )
            t.join(timeout=2.0)
            self.assertTrue(res["ok"])
            self.assertTrue(res["accepted"])
            self.assertTrue(q_beta.empty())

            # Timeout must send command.cancel so stale UI diff banners dismiss cleanly.
            timeout_res = bridge.send_command_sync(
                "diff.propose",
                {"path": str(ws_beta / "app.ts"), "new_content": "export {}"},
                timeout=1.0,
            )
            self.assertTrue(timeout_res.get("timed_out"))
            prop_frame = loop.run_until_complete(asyncio.wait_for(q_beta.get(), timeout=1.0))
            cancel_frame = loop.run_until_complete(asyncio.wait_for(q_beta.get(), timeout=1.0))
            self.assertEqual(prop_frame["type"], "diff.propose")
            self.assertEqual(cancel_frame["type"], "command.cancel")
            self.assertEqual(cancel_frame["command_id"], prop_frame["command_id"])

            # Verify find_vscode_cli detects custom registry install paths cleanly without hardcoded drives.
            fake_cli = self.root / "CustomDriveVSCode" / "bin" / "code.cmd"
            fake_cli.parent.mkdir(parents=True)
            fake_cli.write_text("@echo off\n", encoding="utf-8")
            with (
                patch.object(vb_router.shutil, "which", return_value=None),
                patch.object(vb_router, "_windows_registry_vscode_cli", return_value=str(fake_cli)),
            ):
                self.assertEqual(vb_router.find_vscode_cli(), str(fake_cli))

            from tui_gateway.methods_prompt import _strip_appended_prompt_context

            self.assertEqual(
                _strip_appended_prompt_context("add a link\n\n[VS Code Editor Context]\nActive file: a.html"),
                "add a link",
            )
            self.assertEqual(
                _strip_appended_prompt_context(
                    "add a link to watch onepiece\n\nAdditional user-selected context:\n"
                    "Current Knowledge collection: abc\n<document_evidence>...</document_evidence>"
                ),
                "add a link to watch onepiece",
            )

            import tui_gateway.server as _gw_server
            from tui_gateway.method_ctx import rebind
            from tui_gateway.prompt_turn import _complete_turn_payload
            from types import SimpleNamespace

            bound_complete_payload = rebind(_complete_turn_payload, _gw_server.__dict__)

            fake_st = SimpleNamespace(
                result={"final_response": "ok", "status": "complete"},
                agent=SimpleNamespace(prompt_tokens=0, completion_tokens=0, total_tokens=0),
                error_retained=False,
                error_detail="",
                terminal_callback=None,
                marker_key=None,
                receipt_committed=False,
            )
            fake_session = {"history_lock": threading.Lock()}
            payload, _raw, _status = bound_complete_payload(fake_session, fake_st, None, 80, duration_s=152.34)
            self.assertEqual(payload["duration_s"], 152.34)
        finally:
            bridge.unregister_client(cid_alpha)
            bridge.unregister_client(cid_beta)
            loop.close()

    def test_review_policy_toggle_and_diff_open_contracts(self):
        from hermes_cli.web_routers import vscode_bridge as vb_router

        bridge = store_mod.VSCodeBridgeStore()
        loop = asyncio.new_event_loop()
        queue = asyncio.Queue()
        client_id = bridge.register_client(loop, queue, extension_version="0.2.0")
        target = self.ws_dir / "onepiece.html"
        target.write_text("<a>old</a>", encoding="utf-8")
        bridge.update_context({"workspace_folders": [str(self.ws_dir)]}, client_id=client_id)

        client = TestClient(web_server.app)
        headers = {"X-Hermes-Session-Token": web_server._SESSION_TOKEN}

        try:
            with patch.object(vb_router, "get_vscode_bridge_store", return_value=bridge):
                st0 = client.get("/api/vscode/status", headers=headers)
                self.assertEqual(st0.status_code, 200)
                self.assertFalse(st0.json()["auto_accept"])

                # Auth gate on new routes
                self.assertIn(client.post("/api/vscode/review-policy", json={"auto_accept": True}).status_code, (401, 403))
                self.assertIn(client.post("/api/vscode/diff-open", json={"path": str(target)}).status_code, (401, 403))

                # Queue an edit while review mode is enabled
                bridge.record_review_change(
                    str(target),
                    "<a>new</a>",
                    original_exists=True,
                    original_content="<a>old</a>",
                )
                self.assertEqual(len(bridge.get_review_changes()), 1)

                # Path traversal & out-of-workspace protection on /api/vscode/diff-open
                outside = self.root.parent / "outside-secret.txt"
                trav_abs = client.post("/api/vscode/diff-open", json={"path": str(outside)}, headers=headers)
                self.assertEqual(trav_abs.status_code, 403)
                trav_rel = client.post("/api/vscode/diff-open", json={"path": "../outside-secret.txt"}, headers=headers)
                self.assertEqual(trav_rel.status_code, 403)

                # Valid /api/vscode/diff-open dispatches diff.open with review snapshot
                def reply_open():
                    for _ in range(5):
                        cmd = loop.run_until_complete(asyncio.wait_for(queue.get(), timeout=2.0))
                        if cmd.get("type") == "diff.open":
                            bridge.resolve_command(cmd["command_id"], {"ok": True, "path": cmd["payload"]["path"]})
                            return

                t = threading.Thread(target=reply_open, daemon=True)
                t.start()
                open_res = client.post("/api/vscode/diff-open", json={"path": str(target)}, headers=headers)
                t.join(timeout=2.0)
                self.assertEqual(open_res.status_code, 200)
                self.assertTrue(open_res.json().get("ok"))

                # Enabling auto_accept clears queued items and skips future queueing
                pol_on = client.post("/api/vscode/review-policy", json={"auto_accept": True}, headers=headers)
                self.assertEqual(pol_on.status_code, 200)
                self.assertTrue(pol_on.json()["auto_accept"])
                self.assertEqual(pol_on.json()["changes"], [])
                self.assertEqual(pol_on.json()["resolved"], [str(target.resolve(strict=False))])

                bridge.record_review_change(
                    str(target),
                    "<a>v2</a>",
                    original_exists=True,
                    original_content="<a>new</a>",
                )
                self.assertEqual(bridge.get_review_changes(), [])

                # Switching back to review mode resumes queueing edits
                pol_off = client.post("/api/vscode/review-policy", json={"auto_accept": False}, headers=headers)
                self.assertEqual(pol_off.status_code, 200)
                self.assertFalse(pol_off.json()["auto_accept"])
                bridge.record_review_change(
                    str(target),
                    "<a>v3</a>",
                    original_exists=True,
                    original_content="<a>v2</a>",
                )
                self.assertEqual(len(bridge.get_review_changes()), 1)

                # Non-blocking propose_diff queues for review when auto_accept is False
                # and auto-accepts without queueing when auto_accept is True
                with patch("plugins.vscode_bridge.get_vscode_bridge_store", return_value=bridge):
                    target2 = self.ws_dir / "proposed.html"
                    target2.write_text("<b>old</b>", encoding="utf-8")
                    res_rev = json.loads(propose_diff({"path": str(target2), "new_content": "<b>new</b>"}))
                    self.assertTrue(res_rev["ok"])
                    self.assertTrue(res_rev["queued_for_review"])
                    self.assertFalse(res_rev["auto_accepted"])
                    self.assertEqual(len(bridge.get_review_changes()), 2)

                    client.post("/api/vscode/review-policy", json={"auto_accept": True}, headers=headers)
                    res_auto = json.loads(propose_diff({"path": str(target2), "new_content": "<b>auto</b>"}))
                    self.assertTrue(res_auto["ok"])
                    self.assertTrue(res_auto["auto_accepted"])
                    self.assertFalse(res_auto["queued_for_review"])
                    self.assertEqual(target2.read_text(encoding="utf-8"), "<b>auto</b>")
                    self.assertEqual(bridge.get_review_changes(), [])

                # Invalid JSON body validation
                bad_pol = client.post("/api/vscode/review-policy", json={}, headers=headers)
                self.assertEqual(bad_pol.status_code, 422)
        finally:
            bridge.unregister_client(client_id)
            loop.close()

    def test_history_preserves_intermediate_reasoning_tools_and_persisted_duration(self):
        import tui_gateway.server as _gw_server
        from hermes_state import SessionDB
        from tui_gateway.method_ctx import rebind
        from tui_gateway.session_history import _history_to_messages

        bound_history_to_messages = rebind(_history_to_messages, _gw_server.__dict__)
        db = SessionDB(self.root / "state-history.db")
        try:
            db.create_session("s-hist", source="dashboard", cwd=str(self.ws_dir))
            db.append_message("s-hist", role="user", content="check app", timestamp=1000.0)
            db.append_message(
                "s-hist",
                role="assistant",
                content="",
                reasoning="First inspect package.json.",
                tool_calls=[{"id": "tc-1", "function": {"name": "read_file", "arguments": '{"path":"package.json"}'}}],
                timestamp=1002.0,
            )
            db.append_message("s-hist", role="tool", tool_call_id="tc-1", tool_name="read_file", content='{"dev":"vite"}', timestamp=1003.0)
            db.append_message(
                "s-hist",
                role="assistant",
                content="The app is running on Vite.",
                reasoning_details=[{"type": "reasoning.text", "text": "Confirmed Vite dev server."}],
                timestamp=1014.5,
            )
            self.assertTrue(db.merge_latest_message_metadata("s-hist", role="assistant", metadata={"duration_s": 14.5}))

            raw_hist = db.get_messages_as_conversation("s-hist")
            projected = bound_history_to_messages(raw_hist)
            self.assertEqual([m["role"] for m in projected], ["user", "assistant", "tool", "assistant"])
            self.assertTrue(projected[1]["step_only"])
            self.assertEqual(projected[1]["reasoning"], "First inspect package.json.")
            self.assertEqual(projected[2]["name"], "read_file")
            self.assertEqual(projected[3]["text"], "The app is running on Vite.")
            self.assertEqual(projected[3]["reasoning"], "Confirmed Vite dev server.")
            self.assertEqual(projected[3]["duration_s"], 14.5)

            # Fallback duration when display_metadata.duration_s is absent (legacy chats)
            legacy_proj = bound_history_to_messages([
                {"role": "user", "content": "hi", "timestamp": 2000.0},
                {"role": "assistant", "content": "hello", "timestamp": 2012.25},
            ])
            self.assertEqual(legacy_proj[1]["duration_s"], 12.25)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
