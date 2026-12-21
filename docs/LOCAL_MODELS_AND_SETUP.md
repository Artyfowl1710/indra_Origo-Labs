# Local Models & Windows Setup

## 1. Launching Indra Setu

Run from the repository root:

```bat
start_origo.bat
```

This invokes `start_origo_auto.ps1`, which boots:
1. Local runtime (`origo_runtime`)
2. Dashboard and agent gateway (`hermes_cli.main dashboard`)
3. Electron desktop window (`origo-desktop`)

## 2. Routing Diagram (Local vs Free / Cloud)

```mermaid
flowchart LR
    CFG["data/indra-auto-home/config.yaml"] --> RT["resolve_nexus_target / _resolve_agent_model_runtime"]
    ENV["data/indra-auto-home/.env (API keys only)"] --> RT
    RT --> Local["Local Loopback (127.0.0.1:8100 llama-server or 11434 Ollama)"]
    RT --> FreeAI["FreeAI (HERMES_CUSTOM_FREEAI_API_KEY)"]
    RT --> Req["Requesty Router (HERMES_CUSTOM_REQUESTY_API_KEY)"]
    RT --> OR["OpenRouter (OPENROUTER_API_KEY)"]
    RT --> FW["Fireworks Nexus (FIREWORKS_API_KEY)"]
```

Local loopback URLs (`127.0.0.1`, `localhost`, `::1`) always take priority over global `OPENAI_BASE_URL` env vars inside `agent/fireworks_nexus.py`.

## 3. Running a Local GGUF Model (`llama-server.exe`)

Recommended flags for compact tool-calling GGUF models (example: 3.7B Q4_K_M on port `8100`):

```powershell
$env:LLAMA_ARG_CHAT_TEMPLATE_KWARGS = '{"tool_call_format":"json","reasoning_effort":"low"}'
C:\models\llama-bin\llama-server.exe `
  -m C:\models\<your-model>.gguf `
  --alias <your-alias> `
  --host 127.0.0.1 --port 8100 `
  --ctx-size 32768 -np 1 `
  --flash-attn on `
  --cache-type-k q8_0 --cache-type-v q8_0 `
  --jinja --reasoning-budget 0 --no-reasoning-preserve `
  --temp 0.2
```

## 4. Key `config.yaml` Settings (`data/indra-auto-home/config.yaml`)

```yaml
model:
  default: <your-alias>
  provider: <provider-name>
  base_url: http://127.0.0.1:8100/v1
  max_tokens: 4096
  context_length: 32768

providers:
  <provider-name>:
    name: Local Model
    base_url: http://127.0.0.1:8100/v1
    model: <your-alias>
    discover_models: true
    models:
      <your-alias>:
        input_modalities: [text]
        output_modalities: [text]
        supports_vision: false
        temperature: 0.2

agent:
  reasoning_effort: low
  disabled_toolsets:
    - browser

tool_loop_guardrails:
  warnings_enabled: true
  hard_stop_enabled: true
  non_interactive_hard_stop_enabled: true
  warn_after:
    exact_failure: 2
    same_tool_failure: 3
    idempotent_no_progress: 2
  hard_stop_after:
    exact_failure: 4
    same_tool_failure: 6
    idempotent_no_progress: 4
    blocked_tool: 2

tool_output:
  max_bytes: 50000
  max_lines: 2000
  max_line_length: 2000
```

Notes:
- `supports_vision: false` removes `vision_analyze` from outgoing tool schemas automatically.
- Per-model `temperature` under `providers.<p>.models.<m>.temperature` applies only to that model and never forces low temperature onto cloud models.
- `tool_output` changes hot-reload automatically whenever `config.yaml` changes on disk.
- Removing `browser` from `disabled_toolsets` enables interactive browser tools and `browser_guidance`.

## 5. Free / Hosted OpenAI-Compatible Endpoints

- Open **Keys** (`/env`) to store API keys securely in `data/indra-auto-home/.env`.
- Open **Models** (`/models`) -> **Connect a model endpoint** to test and save any OpenAI-compatible URL (local `llama.cpp`, local `Ollama`, `FreeAI`, `Requesty`, `OpenRouter`, or `Fireworks`).
- Restart Indra once after switching Python backend code or rebuilding `web_dist`.

## 6. VS Code Integration (`integrations/vscode-indra/`)

The bundled VS Code extension connects over loopback HTTP to queue file edits for side-by-side Accept/Reject diff review directly inside VS Code. Toggle between `VSC · Review` and `VSC · Auto` inside the Chat composer once connected.
