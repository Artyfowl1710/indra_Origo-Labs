<div align="center">

# INDRA by Origo Labs

### The Local-First AI Operating Harness That Heals Itself.

**Model-independent. Zero silent failures. Cryptographically proven.**

[[https://img.shields.io/badge/release-v1.8.0--rc.1-f59e0b?style=for-the-badge]](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v1.8.0-rc.1)
[[https://img.shields.io/badge/license-MIT-10b981?style=for-the-badge]](LICENSE)
[[https://img.shields.io/badge/harness%20tests-60%2F60%20passing-22c55e?style=for-the-badge]](EVIDENCE.md)
[[https://img.shields.io/badge/local%20dispatch-0.08s-3b82f6?style=for-the-badge]](EVIDENCE.md)
[[https://img.shields.io/badge/live%20spend-%241.23%20%2F%201.90M%20tokens-8b5cf6?style=for-the-badge]](EVIDENCE.md)
[[https://img.shields.io/badge/platform-Windows%20x64-0ea5e9?style=for-the-badge]](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v1.8.0-rc.1)

**[Watch 3-Min Demo](https://youtu.be/VaGPMDl_C1Q?si=ZFUnSe6nXm66lEL0)** · **[Download v1.8.0-rc.1](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v1.8.0-rc.1)** · **[Proof Ledger (EVIDENCE.md)](EVIDENCE.md)** · **[Changelog](CHANGELOG_PHASES_1_4C.md)** · **[Handbook](https://Artyfowl1710.github.io/indra_Origo-Labs/)**

</div>

> **Most AI agents are thin cloud wrappers** that lock you into one vendor, silently burn tokens on broken JSON loops, and hallucinate "Done."
>
> **Indra is a local-first operating harness** built on Nous Research Hermes. It catches broken tool calls before execution, recovers mid-flight, benchmarks its own upgrades before promoting them, routes across cloud APIs and local Ollama, and signs every run with SHA-256 proof.

---

## Why Indra Beats Cloud-Only Coding CLIs

| Capability | Cloud-Only Coding CLIs | Indra Operating Harness |
| :--- | :--- | :--- |
| **Model Lock-In** | Locked to 1 vendor and 1 pricing tier | **BYOM routing** across 10+ cloud APIs & local Ollama |
| **Self-Healing** | Retries broken tool calls until rate limits die | **Pre-dispatch schema guards + CircuitBreaker + chunked auto-recovery** |
| **Self-Optimization** | Static harness; never learns from failures | **Sandboxed `bench.py` gate** (`keep=False` blocks regressions) |
| **Proof of Work** | Unverified text claims ("I updated the file") | **SHA-256 `EVIDENCE.md` + HTTP exit codes + cost receipts** |
| **Session Continuity** | Context breaks or resets across model switches | **Provider-neutral history sanitizer + `state.db` restart hydration** |
| **Enterprise Privacy** | Pushes raw repo context to cloud by default | **Local RBAC + Execute-Without-View RAG + per-session `personal_temp/`** |
| **Async & Mobile Control** | Trapped in an open terminal window | **Live Telegram/Slack ingress + cron + parallel subagents** |

---

## The Harness That Heals Itself

```mermaid
flowchart LR
    A["Agent Tool Call"] --> B["Pre-Dispatch Guard<br/>(payload_dropped + schema diff)"]
    B -->|"2 identical fails"| C["CircuitBreaker<br/>(circuit_open -> remediation)"]
    B -->|"valid"| D["Local Execution<br/>(0.08s dispatch)"]
    C --> D
    D --> E["Auto-Evidence Engine<br/>(SHA-256 + exit codes + latency)"]
    E --> F["state.db Friction Miner<br/>(43 sessions / 838 msgs)"]
    F --> G["bench.py Regression Gate<br/>(gain >= 10%, reg <= 5%)"]
    G -->|"keep=False"| H["Auto-Rejected<br/>(4 local models blocked)"]
    G -->|"keep=True"| I["Human Approval +<br/>Snapshot Rollback"]
