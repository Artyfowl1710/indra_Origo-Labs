"""Fireworks Nexus first-class provider and speed/savings telemetry (Phase 5).

Targets Fireworks Nexus via OpenAI-compatible HTTP transport while supporting
Phase 4A lossless session sanitization across Fireworks Nexus, Requesty,
OpenRouter, and local endpoints. Captures TTFT, generation speed (tok/s),
prompt/cached/completion tokens, estimated cost, and savings vs frontier models,
persisting telemetry into state.db (nexus_telemetry table).
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

import httpx

try:
    from .session_sanitize import prepare_history_for_model
except Exception:  # pragma: no cover
    def prepare_history_for_model(messages: list, *, supports_reasoning: bool, on_switch_or_hydrate: bool = False) -> list:
        out = []
        for item in messages or []:
            if not isinstance(item, dict):
                continue
            row = dict(item)
            if not supports_reasoning:
                row.pop("reasoning_content", None)
                row.pop("reasoning", None)
                row.pop("thinking", None)
            out.append(row)
        return out


DEFAULT_FRONTIER_INPUT_PER_M = 3.00
DEFAULT_FRONTIER_OUTPUT_PER_M = 15.00

# Approximate per-1M token USD pricing (overridable via env vars).
_PROVIDER_DEFAULT_RATES_PER_M: dict[str, tuple[float, float]] = {
    "fireworks": (0.56, 1.68),
    "fireworks-fast": (0.22, 0.88),
    "requesty": (0.0, 0.0),
    "openrouter": (0.0, 0.0),
    "local": (0.0, 0.0),
    "hosted": (0.80, 2.40),
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
        return val if val >= 0 else default
    except ValueError:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _read_dotenv_fallback(env_path: Path, key: str) -> str:
    """Read a key from a local .env file only if present on disk and not in process env."""
    if not env_path.is_file():
        return ""
    try:
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            if k.strip() == key:
                return v.strip().strip("\"'")
    except OSError:
        return ""
    return ""


def _read_auth_pool_token(provider_id: str) -> str:
    """Resolve an active pooled credential token from auth.json without logging or printing secrets."""
    candidates: list[Path] = []
    hermes_home = os.getenv("HERMES_HOME", "").strip()
    if hermes_home:
        candidates.append(Path(hermes_home) / "auth.json")
    here = Path(__file__).resolve()
    for parent in here.parents:
        auto_auth = parent / "data" / "indra-auto-home" / "auth.json"
        if auto_auth.is_file():
            candidates.append(auto_auth)
            break
    for cand in candidates:
        if not cand.is_file():
            continue
        try:
            raw = json.loads(cand.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        pool = (raw.get("credential_pool") or {}).get(provider_id)
        if isinstance(pool, list):
            for entry in pool:
                if not isinstance(entry, dict):
                    continue
                if entry.get("enabled") is False or entry.get("last_status") == "dead":
                    continue
                tok = str(entry.get("access_token") or entry.get("api_key") or "").strip()
                if tok:
                    return tok
        prov_state = (raw.get("providers") or {}).get(provider_id)
        if isinstance(prov_state, dict):
            tok = str(prov_state.get("api_key") or prov_state.get("access_token") or "").strip()
            if tok:
                return tok
    return ""


def get_env_or_dotenv(key: str) -> str:
    val = os.getenv(key, "").strip()
    if val:
        return val
    # Optional repo/HERMES_HOME .env lookup without ever leaking values into logs.
    candidates: list[Path] = []
    hermes_home = os.getenv("HERMES_HOME", "").strip()
    if hermes_home:
        candidates.append(Path(hermes_home) / ".env")
    here = Path(__file__).resolve()
    for parent in here.parents:
        auto_env = parent / "data" / "indra-auto-home" / ".env"
        if auto_env.is_file():
            candidates.append(auto_env)
            break
    for cand in candidates:
        found = _read_dotenv_fallback(cand, key)
        if found:
            return found
    if key in {"OPENROUTER_API_KEY", "FIREWORKS_API_KEY", "REQUESTY_API_KEY"}:
        pid = key.split("_", 1)[0].lower()
        return _read_auth_pool_token(pid)
    return ""


def _read_user_config_dict() -> dict[str, Any]:
    """Read active profile config.yaml cleanly without failing if PyYAML/file is missing."""
    candidates: list[Path] = []
    hermes_home = os.getenv("HERMES_HOME", "").strip()
    if hermes_home:
        candidates.append(Path(hermes_home) / "config.yaml")
    here = Path(__file__).resolve()
    for parent in here.parents:
        auto_cfg = parent / "data" / "indra-auto-home" / "config.yaml"
        if auto_cfg.is_file():
            candidates.append(auto_cfg)
            break
    for cand in candidates:
        if not cand.is_file():
            continue
        try:
            import yaml

            raw = yaml.safe_load(cand.read_text(encoding="utf-8", errors="replace"))
            if isinstance(raw, dict):
                return raw
        except Exception:
            continue
    return {}


def _registry_provider_base_url(provider_id: str) -> str:
    """Resolve provider base URL dynamically from Hermes provider registry (no hardcoded literals here)."""
    try:
        from hermes_cli.providers import get_provider

        pdef = get_provider(provider_id)
        if pdef and getattr(pdef, "base_url", ""):
            return str(pdef.base_url).strip().rstrip("/")
    except Exception:
        pass
    try:
        from hermes_cli.auth import PROVIDER_REGISTRY

        for entry in PROVIDER_REGISTRY:
            pid = getattr(entry, "id", None) or (entry[0] if isinstance(entry, tuple) and entry else "")
            if str(pid).lower() == provider_id:
                url = getattr(entry, "inference_base_url", None) or (entry[2] if isinstance(entry, tuple) and len(entry) > 2 else "")
                if url and url not in {"oauth_external", "external_process"}:
                    return str(url).strip().rstrip("/")
    except Exception:
        pass
    return ""


def resolve_fireworks_nexus_router(
    *,
    nexus_mode: str | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Resolve Fireworks Nexus Auto routing mode (open_weight vs open+closed) from env or user settings."""
    user_cfg = cfg if isinstance(cfg, dict) else _read_user_config_dict()
    nexus_cfg = user_cfg.get("nexus") if isinstance(user_cfg.get("nexus"), dict) else {}
    aux_cfg = (user_cfg.get("auxiliary") or {}).get("nexus") if isinstance(user_cfg.get("auxiliary"), dict) else {}
    if not isinstance(aux_cfg, dict):
        aux_cfg = {}

    raw_mode = str(
        nexus_mode
        or os.getenv("FIREWORKS_NEXUS_MODE")
        or nexus_cfg.get("routing_mode")
        or aux_cfg.get("routing_mode")
        or "open_weight"
    ).strip().lower()
    if raw_mode in {"hybrid", "open+closed", "open_and_closed", "closed", "frontier"}:
        norm_mode = "open_and_closed"
        env_model = (
            get_env_or_dotenv("FIREWORKS_NEXUS_HYBRID_MODEL")
            or str(nexus_cfg.get("hybrid_model") or "")
            or str(aux_cfg.get("hybrid_model") or "")
        ).strip()
    else:
        norm_mode = "open_weight"
        env_model = (
            get_env_or_dotenv("FIREWORKS_NEXUS_OPEN_MODEL")
            or str(nexus_cfg.get("open_model") or "")
            or str(aux_cfg.get("open_model") or "")
        ).strip()

    explicit_model = (
        get_env_or_dotenv("FIREWORKS_NEXUS_MODEL")
        or str(nexus_cfg.get("model") or "")
        or str(aux_cfg.get("model") or "")
    ).strip()
    prov_cfg = (user_cfg.get("providers") or {}).get("fireworks") if isinstance(user_cfg.get("providers"), dict) else {}
    prov_model = str(prov_cfg.get("model") or "").strip() if isinstance(prov_cfg, dict) else ""
    main_cfg = user_cfg.get("model") if isinstance(user_cfg.get("model"), dict) else {}
    main_model = str(main_cfg.get("default") or "").strip() if str(main_cfg.get("provider") or "").lower() == "fireworks" else ""

    resolved_model = explicit_model or env_model or prov_model or main_model
    return {
        "nexus_mode": norm_mode,
        "model": resolved_model,
    }


def is_loopback_base_url(url: str | None) -> bool:
    """Return True when url points to a local loopback endpoint (no API key required)."""
    raw = str(url or "").strip()
    if not raw:
        return False
    from urllib.parse import urlparse

    parsed = urlparse(raw if "://" in raw else f"//{raw}")
    host = (parsed.hostname or "").strip().lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def describe_nexus_config() -> dict[str, Any]:
    """Return non-secret Fireworks Nexus + active user Keys/Models configuration summary for UI & API."""
    cfg = _read_user_config_dict()
    model_cfg = cfg.get("model") if isinstance(cfg.get("model"), dict) else {}
    active_provider = str(model_cfg.get("provider") or os.getenv("INDRA_NEXUS_PROVIDER") or "auto").strip()
    active_model = str(model_cfg.get("default") or "").strip()
    active_base = str(model_cfg.get("base_url") or "").strip()

    fw_target = resolve_nexus_target(provider="fireworks")
    fw_open = resolve_fireworks_nexus_router(nexus_mode="open_weight", cfg=cfg)
    fw_hybrid = resolve_fireworks_nexus_router(nexus_mode="open_and_closed", cfg=cfg)
    return {
        "active_provider": active_provider,
        "active_model": active_model,
        "active_base_url": active_base,
        "active_is_local": is_loopback_base_url(active_base),
        "fireworks_configured": bool(fw_target["api_key"] and fw_target["base_url"]),
        "fireworks_has_key": bool(fw_target["api_key"]),
        "fireworks_base_url": fw_target["base_url"],
        "fireworks_model": fw_target["model"],
        "nexus_modes": {
            "open_weight": {
                "label": "Nexus Auto (Open-Weight)",
                "model": fw_open["model"],
            },
            "open_and_closed": {
                "label": "Nexus Auto (Open + Closed Claude/GPT)",
                "model": fw_hybrid["model"],
            },
        },
        "configured_providers": [
            pid
            for pid in ("fireworks", "freeai", "openrouter", "requesty", "local", "hosted")
            if bool(resolve_nexus_target(provider=pid).get("api_key") or (pid == "local" and is_loopback_base_url(resolve_nexus_target(provider=pid).get("base_url"))))
        ],
    }


def resolve_state_db_path(db_path: str | Path | None = None) -> Path:
    """Resolve the writable state.db path consistently across app and CLI."""
    if db_path is not None:
        p = Path(db_path).expanduser().resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    explicit = os.getenv("INDRA_STATE_DB", "").strip()
    if explicit:
        p = Path(explicit).expanduser().resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    hermes_home = os.getenv("HERMES_HOME", "").strip()
    if hermes_home:
        p = Path(hermes_home).expanduser().resolve() / "state.db"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    data_dir = os.getenv("INDRA_DATA_DIR", "").strip()
    if data_dir:
        p = Path(data_dir).expanduser().resolve() / "state.db"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    # Locate repo data/ dir from module tree.
    here = Path(__file__).resolve()
    for parent in here.parents:
        data_root = parent / "data"
        if data_root.is_dir():
            for sub in ("indra-auto-home", "indra-home"):
                cand = data_root / sub / "state.db"
                if cand.is_file():
                    return cand.resolve()
            fallback = data_root / "state.db"
            fallback.parent.mkdir(parents=True, exist_ok=True)
            return fallback.resolve()
    local = Path.cwd() / "data" / "state.db"
    local.parent.mkdir(parents=True, exist_ok=True)
    return local.resolve()


def open_state_db(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = resolve_state_db_path(db_path)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    with suppress(sqlite3.OperationalError):
        conn.execute("PRAGMA busy_timeout=10000")
    return conn


def ensure_nexus_telemetry_table(conn: sqlite3.Connection) -> None:
    """Gentle idempotent migration for the nexus_telemetry table."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS nexus_telemetry (
            id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            run_id TEXT NOT NULL DEFAULT '',
            session_id TEXT NOT NULL DEFAULT '',
            provider TEXT NOT NULL DEFAULT 'fireworks',
            model TEXT NOT NULL DEFAULT '',
            ttft_ms REAL NOT NULL DEFAULT 0.0,
            generation_time_ms REAL NOT NULL DEFAULT 0.0,
            tokens_per_sec REAL NOT NULL DEFAULT 0.0,
            prompt_tokens INTEGER NOT NULL DEFAULT 0,
            cached_tokens INTEGER NOT NULL DEFAULT 0,
            completion_tokens INTEGER NOT NULL DEFAULT 0,
            estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
            estimated_savings_usd REAL NOT NULL DEFAULT 0.0,
            cache_hit_ratio REAL NOT NULL DEFAULT 0.0,
            status TEXT NOT NULL DEFAULT 'ok',
            error_code TEXT NOT NULL DEFAULT '',
            is_mock INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    existing = {row[1] for row in conn.execute("PRAGMA table_info(nexus_telemetry)").fetchall()}
    migrations = {
        "run_id": "TEXT NOT NULL DEFAULT ''",
        "session_id": "TEXT NOT NULL DEFAULT ''",
        "provider": "TEXT NOT NULL DEFAULT 'fireworks'",
        "model": "TEXT NOT NULL DEFAULT ''",
        "ttft_ms": "REAL NOT NULL DEFAULT 0.0",
        "generation_time_ms": "REAL NOT NULL DEFAULT 0.0",
        "tokens_per_sec": "REAL NOT NULL DEFAULT 0.0",
        "prompt_tokens": "INTEGER NOT NULL DEFAULT 0",
        "cached_tokens": "INTEGER NOT NULL DEFAULT 0",
        "completion_tokens": "INTEGER NOT NULL DEFAULT 0",
        "estimated_cost_usd": "REAL NOT NULL DEFAULT 0.0",
        "estimated_savings_usd": "REAL NOT NULL DEFAULT 0.0",
        "cache_hit_ratio": "REAL NOT NULL DEFAULT 0.0",
        "status": "TEXT NOT NULL DEFAULT 'ok'",
        "error_code": "TEXT NOT NULL DEFAULT ''",
        "is_mock": "INTEGER NOT NULL DEFAULT 0",
    }
    for col, ddl in migrations.items():
        if col not in existing:
            conn.execute(f"ALTER TABLE nexus_telemetry ADD COLUMN {col} {ddl}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_nexus_telemetry_created ON nexus_telemetry(created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_nexus_telemetry_run ON nexus_telemetry(run_id)")
    conn.commit()


def model_supports_reasoning(model: str = "", explicit: bool | None = None) -> bool:
    """Phase 4A default-False capability gate for thinking/reasoning payloads."""
    if explicit is not None:
        return bool(explicit)
    if _env_bool("INDRA_MODEL_SUPPORTS_REASONING", False):
        return True
    return False


def estimate_cost_and_savings(
    *,
    model: str,
    prompt_tokens: int,
    cached_tokens: int,
    completion_tokens: int,
    provider: str = "fireworks",
) -> tuple[float, float]:
    """Compute estimated USD cost and USD savings vs configurable frontier rates."""
    prov = (provider or "fireworks").strip().lower()
    in_default, out_default = _PROVIDER_DEFAULT_RATES_PER_M.get(prov, (0.56, 1.68))
    if "free" in (model or "").lower() and prov in {"openrouter", "requesty", "freeai"}:
        in_default, out_default = 0.0, 0.0
    if prov == "fireworks":
        in_rate = _env_float("FIREWORKS_INPUT_PER_M", in_default)
        out_rate = _env_float("FIREWORKS_OUTPUT_PER_M", out_default)
    else:
        in_rate = _env_float("INDRA_PROVIDER_INPUT_PER_M", in_default)
        out_rate = _env_float("INDRA_PROVIDER_OUTPUT_PER_M", out_default)

    uncached_prompt = max(0, int(prompt_tokens) - int(cached_tokens))
    # Cached prompt tokens typically receive a 50% prefix cache discount.
    actual_cost = (
        (uncached_prompt * in_rate / 1_000_000.0)
        + (max(0, int(cached_tokens)) * (in_rate * 0.5) / 1_000_000.0)
        + (max(0, int(completion_tokens)) * out_rate / 1_000_000.0)
    )
    frontier_in = _env_float("INDRA_FRONTIER_INPUT_PER_M", DEFAULT_FRONTIER_INPUT_PER_M)
    frontier_out = _env_float("INDRA_FRONTIER_OUTPUT_PER_M", DEFAULT_FRONTIER_OUTPUT_PER_M)
    frontier_cost = (
        (max(0, int(prompt_tokens)) * frontier_in / 1_000_000.0)
        + (max(0, int(completion_tokens)) * frontier_out / 1_000_000.0)
    )
    savings = max(0.0, frontier_cost - actual_cost)
    return round(actual_cost, 6), round(savings, 6)


def resolve_nexus_target(
    provider: str = "fireworks",
    model_override: str | None = None,
    base_url_override: str | None = None,
    api_key_override: str | None = None,
    nexus_mode: str | None = None,
) -> dict[str, str]:
    """Resolve endpoint/model/api_key dynamically from user config/Keys/Models/env without hardcoding."""
    cfg = _read_user_config_dict()
    model_cfg = cfg.get("model") if isinstance(cfg.get("model"), dict) else {}
    providers_cfg = cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {}
    custom_list = cfg.get("custom_providers") if isinstance(cfg.get("custom_providers"), list) else []

    raw_prov = (provider or os.getenv("INDRA_NEXUS_PROVIDER") or model_cfg.get("provider") or "auto").strip().lower()
    if raw_prov == "auto":
        raw_prov = str(model_cfg.get("provider") or os.getenv("INDRA_NEXUS_PROVIDER") or "fireworks").strip().lower()
    prov = raw_prov

    prov_entry = providers_cfg.get(prov) if isinstance(providers_cfg.get(prov), dict) else {}
    if not prov_entry:
        for item in custom_list:
            if isinstance(item, dict) and str(item.get("name") or "").strip().lower() == prov:
                prov_entry = item
                break

    active_matches = str(model_cfg.get("provider") or "").strip().lower() == prov
    active_base = str(model_cfg.get("base_url") or "").strip()
    active_model = str(model_cfg.get("default") or "").strip()
    cfg_base = str(prov_entry.get("base_url") or (active_base if active_matches else "") or "").strip()
    key_env_name = str(prov_entry.get("key_env") or "").strip()
    cfg_key = str(prov_entry.get("api_key") or (get_env_or_dotenv(key_env_name) if key_env_name else "") or "").strip()
    cfg_model = str(prov_entry.get("model") or (active_model if active_matches else "") or "").strip()

    if prov == "local" and not cfg_base and is_loopback_base_url(active_base):
        cfg_base = active_base
        if not cfg_model:
            cfg_model = active_model

    if prov == "fireworks":
        router_info = resolve_fireworks_nexus_router(nexus_mode=nexus_mode, cfg=cfg)
        base_url = (
            base_url_override
            or get_env_or_dotenv("FIREWORKS_BASE_URL")
            or cfg_base
            or _registry_provider_base_url("fireworks")
        ).strip().rstrip("/")
        api_key = (
            api_key_override
            if api_key_override is not None
            else (get_env_or_dotenv("FIREWORKS_API_KEY") or cfg_key)
        ).strip()
        model = (model_override or router_info["model"] or cfg_model).strip()
    elif prov == "requesty":
        base_url = (
            base_url_override
            or get_env_or_dotenv("REQUESTY_BASE_URL")
            or cfg_base
            or _registry_provider_base_url("requesty")
        ).strip().rstrip("/")
        api_key = (
            api_key_override
            if api_key_override is not None
            else (get_env_or_dotenv("HERMES_CUSTOM_REQUESTY_API_KEY") or get_env_or_dotenv("REQUESTY_API_KEY") or cfg_key)
        ).strip()
        model = (model_override or get_env_or_dotenv("REQUESTY_MODEL") or cfg_model).strip()
    elif prov == "openrouter":
        base_url = (
            base_url_override
            or get_env_or_dotenv("OPENROUTER_BASE_URL")
            or cfg_base
            or _registry_provider_base_url("openrouter")
        ).strip().rstrip("/")
        api_key = (
            api_key_override
            if api_key_override is not None
            else (get_env_or_dotenv("OPENROUTER_API_KEY") or cfg_key)
        ).strip()
        model = (model_override or get_env_or_dotenv("OPENROUTER_MODEL") or cfg_model).strip()
    elif prov == "freeai":
        base_url = (
            base_url_override
            or get_env_or_dotenv("FREEAI_BASE_URL")
            or cfg_base
            or _registry_provider_base_url("freeai")
        ).strip().rstrip("/")
        api_key = (
            api_key_override
            if api_key_override is not None
            else (get_env_or_dotenv("HERMES_CUSTOM_FREEAI_API_KEY") or get_env_or_dotenv("FREEAI_API_KEY") or cfg_key)
        ).strip()
        model = (model_override or get_env_or_dotenv("FREEAI_MODEL") or cfg_model).strip()
    else:
        # Prefer explicit config.yaml base_url over global OPENAI_BASE_URL so a cloud
        # env var cannot hijack a local loopback model (e.g. llama-server at 127.0.0.1:8100).
        base_url = (
            base_url_override
            or cfg_base
            or get_env_or_dotenv("OPENAI_BASE_URL")
            or _registry_provider_base_url(prov)
        ).strip().rstrip("/")
        api_key = (
            api_key_override
            if api_key_override is not None
            else (cfg_key or ("" if is_loopback_base_url(base_url) else get_env_or_dotenv("OPENAI_API_KEY")))
        ).strip()
        model = (model_override or cfg_model or get_env_or_dotenv("INDRA_LOCAL_MODEL")).strip()
    return {"provider": prov, "base_url": base_url, "api_key": api_key, "model": model}


def record_nexus_telemetry(row: dict[str, Any], db_path: str | Path | None = None) -> dict[str, Any]:
    """Persist one Nexus telemetry row into state.db and return normalized dict."""
    prompt_toks = max(0, int(row.get("prompt_tokens") or 0))
    cached_toks = max(0, min(prompt_toks, int(row.get("cached_tokens") or 0)))
    comp_toks = max(0, int(row.get("completion_tokens") or 0))
    gen_ms = max(0.0, float(row.get("generation_time_ms") or 0.0))
    ttft_ms = max(0.0, float(row.get("ttft_ms") or 0.0))
    tps = float(row.get("tokens_per_sec") or 0.0)
    if tps <= 0 and comp_toks > 0 and gen_ms > 0:
        tps = comp_toks / (gen_ms / 1000.0)
    cost = row.get("estimated_cost_usd")
    savings = row.get("estimated_savings_usd")
    provider = str(row.get("provider") or "fireworks")
    model = str(row.get("model") or "")
    if cost is None or savings is None:
        calc_cost, calc_sav = estimate_cost_and_savings(
            model=model,
            prompt_tokens=prompt_toks,
            cached_tokens=cached_toks,
            completion_tokens=comp_toks,
            provider=provider,
        )
        if cost is None:
            cost = calc_cost
        if savings is None:
            savings = calc_sav
    hit_ratio = (cached_toks / prompt_toks) if prompt_toks > 0 else 0.0
    record = {
        "id": str(row.get("id") or uuid.uuid4().hex[:16]),
        "created_at": str(row.get("created_at") or _utc_now()),
        "run_id": str(row.get("run_id") or "")[:64],
        "session_id": str(row.get("session_id") or "")[:64],
        "provider": provider[:64],
        "model": model[:180],
        "ttft_ms": round(ttft_ms, 2),
        "generation_time_ms": round(gen_ms, 2),
        "tokens_per_sec": round(tps, 2),
        "prompt_tokens": prompt_toks,
        "cached_tokens": cached_toks,
        "completion_tokens": comp_toks,
        "estimated_cost_usd": round(float(cost), 6),
        "estimated_savings_usd": round(float(savings), 6),
        "cache_hit_ratio": round(hit_ratio, 4),
        "status": str(row.get("status") or "ok")[:32],
        "error_code": str(row.get("error_code") or "")[:64],
        "is_mock": 1 if bool(row.get("is_mock")) else 0,
    }
    conn = open_state_db(db_path)
    try:
        ensure_nexus_telemetry_table(conn)
        conn.execute(
            """
            INSERT OR REPLACE INTO nexus_telemetry (
                id, created_at, run_id, session_id, provider, model,
                ttft_ms, generation_time_ms, tokens_per_sec,
                prompt_tokens, cached_tokens, completion_tokens,
                estimated_cost_usd, estimated_savings_usd, cache_hit_ratio,
                status, error_code, is_mock
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record["id"], record["created_at"], record["run_id"], record["session_id"],
                record["provider"], record["model"], record["ttft_ms"], record["generation_time_ms"],
                record["tokens_per_sec"], record["prompt_tokens"], record["cached_tokens"],
                record["completion_tokens"], record["estimated_cost_usd"], record["estimated_savings_usd"],
                record["cache_hit_ratio"], record["status"], record["error_code"], record["is_mock"],
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return record


def summarize_nexus_telemetry(
    db_path: str | Path | None = None,
    limit: int = 20,
    *,
    include_mock: bool = False,
) -> dict[str, Any]:
    """Return live aggregate speed, cache efficiency, and cost savings metrics (excluding is_mock=1 by default)."""
    conn = open_state_db(db_path)
    try:
        ensure_nexus_telemetry_table(conn)
        where_clause = "" if include_mock else "WHERE COALESCE(is_mock, 0) = 0"
        agg = conn.execute(
            f"""
            SELECT
                COUNT(*) AS calls,
                COALESCE(AVG(CASE WHEN tokens_per_sec > 0 THEN tokens_per_sec END), 0.0) AS avg_tps,
                COALESCE(AVG(CASE WHEN ttft_ms > 0 THEN ttft_ms END), 0.0) AS avg_ttft,
                COALESCE(SUM(prompt_tokens), 0) AS sum_prompt,
                COALESCE(SUM(cached_tokens), 0) AS sum_cached,
                COALESCE(SUM(completion_tokens), 0) AS sum_completion,
                COALESCE(SUM(estimated_cost_usd), 0.0) AS sum_cost,
                COALESCE(SUM(estimated_savings_usd), 0.0) AS sum_savings
            FROM nexus_telemetry
            {where_clause}
            """
        ).fetchone()
        mock_row = conn.execute(
            "SELECT COUNT(*) AS mock_calls FROM nexus_telemetry WHERE COALESCE(is_mock, 0) = 1"
        ).fetchone()
        rows = conn.execute(
            f"SELECT * FROM nexus_telemetry {where_clause} ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 100)),),
        ).fetchall()
        recent = [dict(r) for r in rows]
        sum_prompt = int(agg["sum_prompt"] or 0)
        sum_cached = int(agg["sum_cached"] or 0)
        return {
            "calls": int(agg["calls"] or 0),
            "mock_calls": int((mock_row["mock_calls"] if mock_row else 0) or 0),
            "avg_tokens_per_sec": round(float(agg["avg_tps"] or 0.0), 2),
            "avg_ttft_ms": round(float(agg["avg_ttft"] or 0.0), 2),
            "total_prompt_tokens": sum_prompt,
            "total_cached_tokens": sum_cached,
            "total_completion_tokens": int(agg["sum_completion"] or 0),
            "cache_hit_ratio": round((sum_cached / sum_prompt) if sum_prompt > 0 else 0.0, 4),
            "total_cost_usd": round(float(agg["sum_cost"] or 0.0), 6),
            "total_savings_usd": round(float(agg["sum_savings"] or 0.0), 6),
            "last_model": recent[0]["model"] if recent else None,
            "last_provider": recent[0]["provider"] if recent else None,
            "recent": recent,
        }
    finally:
        conn.close()


def _approx_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4) if text else 0


class FireworksNexusClient:
    """OpenAI-compatible client for Fireworks Nexus with streaming telemetry & Phase 4A safety."""

    def __init__(
        self,
        *,
        provider: str = "fireworks",
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        db_path: str | Path | None = None,
        timeout: float = 45.0,
        supports_reasoning: bool | None = None,
        nexus_mode: str | None = None,
        is_mock: bool = False,
        http_transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        cfg = resolve_nexus_target(provider, model, base_url, api_key, nexus_mode=nexus_mode)
        self.provider = cfg["provider"]
        self.base_url = cfg["base_url"]
        self.api_key = cfg["api_key"]
        self.model = cfg["model"]
        self.db_path = db_path
        self.timeout = float(timeout)
        self.supports_reasoning = supports_reasoning
        self.is_mock = bool(is_mock or (self.api_key in {"demo-mock-key", "mock-key"}))
        self._http_transport = http_transport
        self._async_transport = async_transport
        self._last_provider: str | None = None

    def hot_swap(
        self,
        *,
        provider: str,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        supports_reasoning: bool | None = None,
    ) -> dict[str, Any]:
        """Hot-swap target provider/model mid-chat cleanly with Phase 4A sanitization."""
        prev = self.provider
        cfg = resolve_nexus_target(provider, model, base_url, api_key)
        self._last_provider = prev
        self.provider = cfg["provider"]
        self.base_url = cfg["base_url"]
        self.api_key = cfg["api_key"]
        self.model = cfg["model"]
        self.supports_reasoning = supports_reasoning
        return {"previous_provider": prev, "active_provider": self.provider, "model": self.model, "endpoint": self.base_url}

    def prepare_messages(self, messages: list[dict[str, Any]], *, force_sanitize: bool = False) -> list[dict[str, Any]]:
        sr = model_supports_reasoning(self.model, self.supports_reasoning)
        switched = force_sanitize or (self._last_provider is not None and self._last_provider != self.provider)
        return prepare_history_for_model(messages, supports_reasoning=sr, on_switch_or_hydrate=switched)

    def _headers(self, stream: bool = False) -> dict[str, str]:
        headers = {
            "Accept": "text/event-stream" if stream else "application/json",
            "Content-Type": "application/json",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _extract_usage(self, packet: dict[str, Any], clean_messages: list[dict[str, Any]], content: str) -> tuple[int, int, int]:
        usage = packet.get("usage") if isinstance(packet.get("usage"), dict) else {}
        prompt_toks = int(usage.get("prompt_tokens") or 0)
        comp_toks = int(usage.get("completion_tokens") or 0)
        cached_toks = int(usage.get("cached_tokens") or 0)
        details = usage.get("prompt_tokens_details")
        if isinstance(details, dict) and not cached_toks:
            cached_toks = int(details.get("cached_tokens") or 0)
        if prompt_toks <= 0:
            prompt_toks = sum(_approx_tokens(str(m.get("content") or "")) for m in clean_messages)
        if comp_toks <= 0:
            comp_toks = _approx_tokens(content)
        return prompt_toks, cached_toks, comp_toks

    def chat_completion(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        run_id: str = "",
        session_id: str = "",
        stream: bool = False,
        response_format: dict[str, Any] | None = None,
        on_token: Callable[[str], None] | None = None,
        persist_telemetry: bool = True,
        is_mock: bool | None = None,
    ) -> dict[str, Any]:
        """Run a synchronous chat completion against Fireworks Nexus or compatible endpoint."""
        row_is_mock = self.is_mock if is_mock is None else bool(is_mock)
        if not row_is_mock and self._http_transport is None and (not self.base_url or not self.model):
            raise RuntimeError(
                f"Provider '{self.provider}' is not configured (base_url={bool(self.base_url)}, model={bool(self.model)}). "
                "Configure Keys / Models settings or FIREWORKS_BASE_URL / FIREWORKS_NEXUS_MODEL."
            )
        clean_messages = self.prepare_messages(messages, force_sanitize=True)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": clean_messages,
            "temperature": temperature,
            "max_tokens": max(1, min(int(max_tokens), 16384)),
            "stream": bool(stream),
        }
        if response_format is not None:
            payload["response_format"] = response_format
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        started = time.perf_counter()
        first_token_at: float | None = None
        content_parts: list[str] = []
        calls: dict[int, dict[str, Any]] = {}
        usage_packet: dict[str, Any] = {}
        status = "ok"
        error_code = ""
        msg: dict[str, Any] = {"role": "assistant", "content": ""}

        stream_timeout = httpx.Timeout(connect=10.0, read=60.0, write=15.0, pool=10.0)
        wall_limit = max(95.0, float(self.timeout))
        with httpx.Client(timeout=stream_timeout, transport=self._http_transport, follow_redirects=False) as client:
            url = f"{self.base_url}/chat/completions"
            max_retries = 0 if self._http_transport is not None else 2
            for attempt in range(max_retries + 1):
                started = time.perf_counter()
                first_token_at = None
                content_parts = []
                calls = {}
                usage_packet = {}
                if stream:
                    with client.stream("POST", url, json=payload, headers=self._headers(stream=True)) as resp:
                        if resp.status_code in {429, 502, 503, 504} and attempt < max_retries:
                            retry_hdr = resp.headers.get("retry-after", "")
                            try:
                                wait_s = min(5.0, max(0.5, float(retry_hdr))) if retry_hdr else min(4.0, 1.5 * (attempt + 1))
                            except ValueError:
                                wait_s = min(4.0, 1.5 * (attempt + 1))
                            time.sleep(wait_s)
                            continue
                        if resp.status_code >= 400:
                            status = "error"
                            error_code = f"HTTP_{resp.status_code}"
                            if persist_telemetry:
                                record_nexus_telemetry(
                                    {"run_id": run_id, "session_id": session_id, "provider": self.provider,
                                     "model": self.model, "status": status, "error_code": error_code},
                                    db_path=self.db_path,
                                )
                            snippet = resp.read().decode("utf-8", "replace")[:260].replace("\n", " ")
                            raise RuntimeError(f"Nexus provider returned HTTP {resp.status_code}: {snippet}")
                        ctype = resp.headers.get("content-type", "").lower()
                        if "text/event-stream" not in ctype:
                            raw_body = json.loads(resp.read().decode("utf-8", "replace"))
                            first_token_at = time.perf_counter()
                            msg = self._parse_non_stream_message(raw_body)
                            content_parts.append(str(msg.get("content") or ""))
                            usage_packet = raw_body
                        else:
                            for line in resp.iter_lines():
                                if (time.perf_counter() - started) > wall_limit:
                                    raise httpx.ReadTimeout(f"Streaming completion exceeded wall-clock timeout ({wall_limit:.0f}s).")
                                if not line or not line.startswith("data:"):
                                    continue
                                data = line[5:].strip()
                                if data == "[DONE]":
                                    break
                                try:
                                    pkt = json.loads(data)
                                except ValueError:
                                    continue
                                if not isinstance(pkt, dict):
                                    continue
                                if pkt.get("usage"):
                                    usage_packet = pkt
                                choices = pkt.get("choices") or []
                                if choices and isinstance(choices[0], dict):
                                    delta = choices[0].get("delta") or {}
                                    tok = delta.get("content")
                                    has_reasoning = bool(delta.get("reasoning") or delta.get("reasoning_content") or delta.get("reasoning_details"))
                                    has_tool_delta = bool(delta.get("tool_calls"))
                                    if (isinstance(tok, str) and tok) or has_reasoning or has_tool_delta:
                                        if first_token_at is None:
                                            first_token_at = time.perf_counter()
                                    if isinstance(tok, str) and tok:
                                        content_parts.append(tok)
                                        if on_token:
                                            on_token(tok)
                                    for tc in delta.get("tool_calls") or []:
                                        if not isinstance(tc, dict):
                                            continue
                                        idx = int(tc.get("index", 0))
                                        entry = calls.setdefault(
                                            idx,
                                            {"id": tc.get("id") or f"call_{idx}", "type": "function", "function": {"name": "", "arguments": ""}},
                                        )
                                        fn = tc.get("function") or {}
                                        if fn.get("name"):
                                            entry["function"]["name"] += fn["name"]
                                        if fn.get("arguments"):
                                            entry["function"]["arguments"] += fn["arguments"]
                            msg = {"role": "assistant", "content": "".join(content_parts)}
                            if calls:
                                msg["tool_calls"] = [calls[k] for k in sorted(calls)]
                        break
                else:
                    resp = client.post(url, json=payload, headers=self._headers(stream=False))
                    first_token_at = time.perf_counter()
                    if resp.status_code in {429, 502, 503, 504} and attempt < max_retries:
                        retry_hdr = resp.headers.get("retry-after", "")
                        try:
                            wait_s = min(5.0, max(0.5, float(retry_hdr))) if retry_hdr else min(4.0, 1.5 * (attempt + 1))
                        except ValueError:
                            wait_s = min(4.0, 1.5 * (attempt + 1))
                        time.sleep(wait_s)
                        continue
                    if resp.status_code == 400 and "response_format" in payload:
                        err_low = (resp.text or "").lower()
                        if "response_format" in err_low or "json_object" in err_low or "unsupported" in err_low:
                            payload.pop("response_format", None)
                            resp = client.post(url, json=payload, headers=self._headers(stream=False))
                            first_token_at = time.perf_counter()
                    if resp.status_code >= 400:
                        status = "error"
                        error_code = f"HTTP_{resp.status_code}"
                        if persist_telemetry:
                            record_nexus_telemetry(
                                {"run_id": run_id, "session_id": session_id, "provider": self.provider,
                                 "model": self.model, "status": status, "error_code": error_code,
                                 "is_mock": row_is_mock},
                                db_path=self.db_path,
                            )
                        snippet = (resp.text or "")[:260].replace("\n", " ")
                        raise RuntimeError(f"Nexus provider returned HTTP {resp.status_code}: {snippet}")
                    raw_body = resp.json()
                    msg = self._parse_non_stream_message(raw_body)
                    content_parts.append(str(msg.get("content") or ""))
                    usage_packet = raw_body
                    break

        finished = time.perf_counter()
        if first_token_at is None:
            first_token_at = finished
        ttft_ms = (first_token_at - started) * 1000.0
        gen_ms = max(10.0, (finished - first_token_at) * 1000.0) if (stream and (finished - first_token_at) >= 0.02) else max(10.0, (finished - started) * 1000.0)
        full_text = str(msg.get("content") or "")
        prompt_toks, cached_toks, comp_toks = self._extract_usage(usage_packet, clean_messages, full_text)
        tps = comp_toks / (gen_ms / 1000.0) if comp_toks > 0 else 0.0
        cost, savings = estimate_cost_and_savings(
            model=str(usage_packet.get("model") or self.model),
            prompt_tokens=prompt_toks,
            cached_tokens=cached_toks,
            completion_tokens=comp_toks,
            provider=self.provider,
        )
        telemetry = {
            "run_id": run_id,
            "session_id": session_id,
            "provider": self.provider,
            "model": str(usage_packet.get("model") or self.model),
            "ttft_ms": round(ttft_ms, 2),
            "generation_time_ms": round(gen_ms, 2),
            "tokens_per_sec": round(tps, 2),
            "prompt_tokens": prompt_toks,
            "cached_tokens": cached_toks,
            "completion_tokens": comp_toks,
            "estimated_cost_usd": cost,
            "estimated_savings_usd": savings,
            "status": status,
            "error_code": error_code,
            "is_mock": 1 if row_is_mock else 0,
        }
        if persist_telemetry:
            telemetry = record_nexus_telemetry(telemetry, db_path=self.db_path)
        return {"message": msg, "telemetry": telemetry, "raw": usage_packet}

    @staticmethod
    def _parse_non_stream_message(body: dict[str, Any]) -> dict[str, Any]:
        choices = body.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise RuntimeError("Invalid completion response: missing choices")
        msg = choices[0].get("message")
        if not isinstance(msg, dict):
            raise RuntimeError("Invalid completion response: missing message")
        out = dict(msg)
        out.setdefault("role", "assistant")
        if isinstance(out.get("content"), list):
            parts = [str(p.get("text") or "") for p in out["content"] if isinstance(p, dict) and p.get("text")]
            out["content"] = "\n".join(parts)
        return out
