# Indra Setu Documentation Index

Welcome to the **Indra Setu (`2.0.1-setu`)** documentation suite. Every guide is written against the live repository code and includes Mermaid diagrams where architecture or control flow matters.

- **Website & Embedded Demo:** [artyfowl1710.github.io/indra_Origo-Labs](https://artyfowl1710.github.io/indra_Origo-Labs/)
- **Demo Video (MP4):** [`indra-v2.0.0-setu-demo.mp4`](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/download/v2.0.1-setu/indra-v2.0.0-setu-demo.mp4)
- **Local Model (Hugging Face):** [`Mihir1729/indra-k2-horizon-3.7b-v2-GGUF`](https://huggingface.co/Mihir1729/indra-k2-horizon-3.7b-v2-GGUF)

## Reading Paths

### 1. New Users
1. [User Guide](USER_GUIDE.md) - Every tab in the desktop window and how to work with projects, files, peers, and permissions.
2. [Local Models & Setup](LOCAL_MODELS_AND_SETUP.md) - Launch Indra on Windows, run local GGUF models with `llama-server.exe`, and configure free or hosted OpenAI-compatible routers.
3. [Security & Permissions](SECURITY_AND_PERMISSIONS.md) - Understand `Ask`, `Allow for Me`, `Turbo`, `Block web`, Org RBAC, and the Ed25519 Audit Chain.

### 2. Engineers & Contributors
1. [Architecture](ARCHITECTURE.md) - Process boundaries, request lifecycle, loop guardrails, and SQLite persistence.
2. [Modules & Code Map](MODULES_AND_CODE_MAP.md) - What every top-level directory and key Python/TypeScript module owns.
3. [Nexus & Proof](NEXUS_AND_PROOF.md) - Scheduler pipeline, Builder + Skeptic Verifier, Failure Museum, `verification_evidence.db`, and Proof Card receipts.
4. [Release Notes (Setu)](RELEASE_NOTES_SETU.md) - Release scope, verified fixes, and known limitations.

## Diagram Directory

- **System Overview**: [README.md](../README.md) and [ARCHITECTURE.md](ARCHITECTURE.md)
- **Single-Turn Chat & Tool Execution Sequence**: [ARCHITECTURE.md](ARCHITECTURE.md)
- **Component Dependency Map**: [MODULES_AND_CODE_MAP.md](MODULES_AND_CODE_MAP.md)
- **Approval, Turbo, ContentGuard & Loop Guardrail Gate**: [SECURITY_AND_PERMISSIONS.md](SECURITY_AND_PERMISSIONS.md)
- **Nexus Dual-Brain & Proof Card Pipeline**: [NEXUS_AND_PROOF.md](NEXUS_AND_PROOF.md)
- **Local vs Cloud Routing Resolution**: [LOCAL_MODELS_AND_SETUP.md](LOCAL_MODELS_AND_SETUP.md)
