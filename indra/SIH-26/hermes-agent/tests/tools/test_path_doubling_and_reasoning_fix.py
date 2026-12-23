"""Regression tests for path-doubling guard, reasoning overrides, and Cloudflare 405 probe."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import tools.file_tools_paths as ftp
import tools.terminal_tool as terminal_tool


def test_path_doubling_reanchors_after_terminal_cd(tmp_path, monkeypatch):
    ws = tmp_path / "workspace"
    sub = ws / "outputs" / "dag_engine"
    sub.mkdir(parents=True)
    monkeypatch.setattr(terminal_tool, "_task_env_overrides", {})
    monkeypatch.setattr(terminal_tool, "_session_cwd", {})

    terminal_tool.register_task_env_overrides("sess-dag", {"cwd": str(ws)})
    # Simulate terminal running: cd outputs/dag_engine && python -m unittest
    terminal_tool.record_session_cwd("sess-dag", str(sub))

    # Relative path repeating the subdir MUST anchor to workspace root.
    resolved_same = ftp._resolve_path_for_task("outputs/dag_engine/dag_engine.py", task_id="sess-dag")
    assert resolved_same == (ws / "outputs" / "dag_engine" / "dag_engine.py")

    # Relative path repeating outputs/ for a sibling MUST anchor to workspace root.
    resolved_other = ftp._resolve_path_for_task("outputs/other/report.md", task_id="sess-dag")
    assert resolved_other == (ws / "outputs" / "other" / "report.md")

    # Plain filename inside the drifted cwd MUST still resolve under the subdir.
    resolved_local = ftp._resolve_path_for_task("dag_engine.py", task_id="sess-dag")
    assert resolved_local == (sub / "dag_engine.py")


def test_reasoning_params_honors_explicit_true_override():
    from agent.reasoning_params import ReasoningParamsMixin

    class _Dummy(ReasoningParamsMixin):
        provider = "requesty"
        model = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
        _base_url_lower = "https://router.requesty.ai/v1"

        def _is_openrouter_url(self):
            return False

    cfg = {
        "providers": {
            "requesty": {
                "models": {
                    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning": {
                        "supports_reasoning": True
                    }
                }
            }
        }
    }
    with patch("hermes_cli.config.load_config_readonly", return_value=cfg):
        assert _Dummy()._supports_reasoning_extra_body() is True

    cfg_off = {
        "providers": {
            "requesty": {
                "models": {
                    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning": {
                        "supports_reasoning": False
                    }
                }
            }
        }
    }
    with patch("hermes_cli.config.load_config_readonly", return_value=cfg_off):
        assert _Dummy()._supports_reasoning_extra_body() is False


def test_transport_emits_top_level_reasoning_effort_for_non_openrouter():
    from agent.transports.chat_completions import ChatCompletionsTransport

    t = ChatCompletionsTransport()
    kw_off = t.build_kwargs(
        model="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
        messages=[{"role": "user", "content": "hi"}],
        base_url="https://router.requesty.ai/v1",
        supports_reasoning=True,
        reasoning_config={"enabled": False},
    )
    assert kw_off.get("reasoning_effort") == "none"
    assert "extra_body" not in kw_off

    kw_low = t.build_kwargs(
        model="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
        messages=[{"role": "user", "content": "hi"}],
        base_url="https://router.requesty.ai/v1",
        supports_reasoning=True,
        reasoning_config={"enabled": True, "effort": "low"},
    )
    assert kw_low.get("reasoning_effort") == "low"
    assert "extra_body" not in kw_low

    # OpenRouter keeps extra_body.reasoning unchanged.
    kw_or = t.build_kwargs(
        model="openai/gpt-5",
        messages=[{"role": "user", "content": "hi"}],
        base_url="https://openrouter.ai/api/v1",
        is_openrouter=True,
        supports_reasoning=True,
        reasoning_config={"enabled": False},
    )
    assert kw_or["extra_body"]["reasoning"] == {"enabled": False, "effort": "none"}


def test_custom_profile_sends_reasoning_effort_none_only_when_declared_capable():
    from plugins.model_providers.custom import CustomProfile

    prof = CustomProfile(name="custom", base_url="")
    eb_on, tl_on = prof.build_api_kwargs_extras(
        reasoning_config={"enabled": False},
        supports_reasoning=True,
        base_url="https://api.cloudflare.com/client/v4/accounts/abc/ai/v1",
    )
    assert tl_on == {"reasoning_effort": "none"}
    assert eb_on == {}

    eb_unset, tl_unset = prof.build_api_kwargs_extras(
        reasoning_config={"enabled": False},
        supports_reasoning=False,
        base_url="http://127.0.0.1:11434/v1",
    )
    assert tl_unset == {}
    assert eb_unset == {}


def test_validate_custom_endpoint_cloudflare_405():
    from hermes_cli.web_models import CustomEndpointUpdate
    from hermes_cli.web_routers.config_env import validate_custom_endpoint

    class _FakeResp:
        def __init__(self, status_code):
            self.status_code = status_code
            self.is_success = 200 <= status_code < 300

    calls = []

    class _FakeClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, headers=None):
            calls.append(url)
            if url.endswith("/models"):
                return _FakeResp(405)
            return _FakeResp(200)

    body = CustomEndpointUpdate(
        name="Cloudflare",
        base_url="https://api.cloudflare.com/client/v4/accounts/acct123/ai/v1",
        model="@cf/qwen/qwen3.8-27b",
        api_key="test-key",
    )
    with patch("httpx.AsyncClient", _FakeClient):
        res = asyncio.run(validate_custom_endpoint(body))
    assert res["ok"] is True
    assert res["reachable"] is True
    assert "GET /models is unsupported" in res["message"]
    assert any("ai/models/search" in u for u in calls)
