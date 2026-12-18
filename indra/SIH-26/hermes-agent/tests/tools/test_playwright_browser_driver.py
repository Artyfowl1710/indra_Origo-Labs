"""Tests for Playwright local browser fallback and local-file/approval safety."""

from __future__ import annotations

import json
import pytest

from tools import browser_tool as bt
from tools import browser_tool_cloud as bt_cloud
from tools import browser_tool_install as bt_install
from tools import browser_tool_lifecycle as bt_lifecycle
from tools import playwright_browser_driver as pw_driver


@pytest.fixture(autouse=True)
def _reset_browser_state(monkeypatch):
    monkeypatch.setenv("INDRA_BROWSER_HEADLESS", "1")
    bt._cached_agent_browser = None
    bt._agent_browser_resolved = False
    bt._cached_chromium_installed = None
    bt._active_sessions.clear()
    bt._last_active_session_key.clear()
    yield
    bt_lifecycle.cleanup_all_browsers()


def test_local_file_security_blocks_unc_sensitive_and_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    secret = tmp_path / ".env"
    secret.write_text("API_KEY=secret", encoding="utf-8")
    db_file = tmp_path / "app.sqlite3"
    db_file.write_text("sqlite", encoding="utf-8")

    monkeypatch.setattr(bt_cloud, "_is_local_backend", lambda: True)
    monkeypatch.setattr(bt_install, "_find_agent_browser", lambda **_kw: bt.NPX_AGENT_BROWSER_SENTINEL)

    for bad in (
        r"\\server\share\index.html",
        str(secret),
        str(db_file),
        str(tmp_path / "does_not_exist.html"),
    ):
        res = json.loads(bt.browser_navigate(bad, task_id="sec-test"))
        assert res["success"] is False, f"Expected failure for {bad}: {res}"

    # file:// refused when cloud backend is active
    html = tmp_path / "demo.html"
    html.write_text("<h1>Hello</h1>", encoding="utf-8")
    monkeypatch.setattr(bt_cloud, "_is_local_backend", lambda: False)
    res_cloud = json.loads(bt.browser_navigate(str(html), task_id="sec-cloud"))
    assert res_cloud["success"] is False
    assert "local browser backend" in res_cloud["error"].lower()


def test_browser_navigate_honors_approval_deny_mode(monkeypatch):
    monkeypatch.setattr(bt_cloud, "_is_local_backend", lambda: True)
    monkeypatch.setattr(
        "tools.approval._nexus_policy_for_runtime",
        lambda: {"permission_mode": "deny"},
    )
    res = json.loads(bt.browser_navigate("https://example.com", task_id="deny-test"))
    assert res["success"] is False
    assert "allow-for-me" in res["error"].lower()


@pytest.mark.skipif(not pw_driver.playwright_driver_available(), reason="Playwright Node driver unavailable")
def test_playwright_end_to_end_local_html_interaction(tmp_path, monkeypatch):
    page_file = tmp_path / "interactive.html"
    page_file.write_text(
        """<!doctype html>
<html>
  <head><title>Indra Browser E2E</title></head>
  <body>
    <h1>Welcome</h1>
    <input id="name" aria-label="Your Name" type="text" />
    <button id="go" type="button" onclick="
      const v = document.getElementById('name').value;
      document.getElementById('out').textContent = 'Hi ' + v;
      console.log('clicked-with:' + v);
    ">Run Action</button>
    <div id="out">Waiting</div>
  </body>
</html>""",
        encoding="utf-8",
    )

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(bt_cloud, "_is_local_backend", lambda: True)
    monkeypatch.setattr(bt_install, "_find_agent_browser", lambda **_kw: bt.NPX_AGENT_BROWSER_SENTINEL)
    monkeypatch.setattr("tools.approval._is_gateway_approval_context", lambda: False)
    monkeypatch.setattr("tools.approval._is_interactive_cli", lambda: False)

    nav = json.loads(bt.browser_navigate("interactive.html", task_id="e2e-pw"))
    assert nav["success"] is True, nav
    assert "Indra Browser E2E" in nav.get("title", "")
    snap = nav.get("snapshot", "")
    assert "Your Name" in snap and "Run Action" in snap

    # Find refs for input & button
    import re
    input_ref = re.search(r"Your Name.*?\[(@e\d+)\]", snap).group(1)
    btn_ref = re.search(r"Run Action.*?\[(@e\d+)\]", snap).group(1)

    typed = json.loads(bt.browser_type(input_ref, "IndraUser", task_id="e2e-pw"))
    assert typed["success"] is True, typed

    clicked = json.loads(bt.browser_click(btn_ref, task_id="e2e-pw"))
    assert clicked["success"] is True, clicked

    after = json.loads(bt.browser_snapshot(task_id="e2e-pw"))
    assert "Hi IndraUser" in after.get("snapshot", "")

    cons = json.loads(bt.browser_console(task_id="e2e-pw"))
    assert cons["success"] is True
    assert any("clicked-with:IndraUser" in m["text"] for m in cons["console_messages"])
