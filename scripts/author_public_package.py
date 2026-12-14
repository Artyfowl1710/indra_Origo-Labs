"""Author the public handbook and curated evidence without touching user state."""
from pathlib import Path
import json, shutil, hashlib, re

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT.parent/'github-ready/indra_Origo-Labs'
CORE=DEST/'indra/SIH-26/hermes-agent'

def put(name,text):
 p=DEST/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text.strip()+'\n',encoding='utf-8')

def main():
 put('.gitignore',r'''
# Personal state and secrets. Never upload your working profile.
.env
.env.*
!.env.example
!.env.sample
!.env.template
data/
logs/
outputs/
artifacts/
workspace/
workspaces/
node_modules/
.venv/
.indra-python/
__pycache__/
*.py[cod]
.pytest_cache/
.pytest-cache/
.origo-test-temp/
.mypy_cache/
.ruff_cache/
*.egg-info/
build/
dist/
dist-electron/
site/
release-assets/
*.sqlite*
*.db
*.db-wal
*.db-shm
*.log
*.pem
*.key
*.p12
*.pfx
*.jks
*.keystore
*.gguf
*.safetensors
*.onnx
*.pt
*.pth
*.exe
*.dll
*.pyd
*.zip
*.7z
*.apk
*.aab
.gradle/
local.properties
.DS_Store
Thumbs.db
# Deliberately reviewed, fictional demo outputs are public evidence.
!examples/recorded-run/outputs/
!examples/recorded-run/outputs/**
# Synthetic fixtures and examples must remain available to tests.
!**/tests/fixtures/**
''')
 # Replace the raw import manifest, which included a workstation path.
 shutil.copy2(DEST/'provenance/imported-source-hashes.json',DEST/'indra/IMPORT_MANIFEST.json')
 put('README.md','''
# Indra · Origo Labs

**An agent workstation that turns a project goal into inspectable work: files, tests, approval decisions and a verifiable handoff.**

Built on an existing local-first SIH agent foundation. This submission focuses on the desktop workbench, scoped project/knowledge workflow, model routing, verifiable goal completion and phone control developed and refined during the hackathon. [What is new, what is inherited](HACKATHON.md).

![Indra workbench](docs/media/hero.webp)

[Download Windows release candidate](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/tag/v1.8.0-rc.1) · [User handbook](docs/handbook/index.md) · [Documentation website](https://Artyfowl1710.github.io/indra_Origo-Labs/) · [Evidence gallery](docs/handbook/evidence.md) · [Security](SECURITY.md)

Release links and the website become available after the maintainer publishes this prepared package. This is a **Windows x64 release candidate**, with independent testing on another PC still required.

## Watch the work, then inspect it

The [three-minute real-footage cut](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/download/v1.8.0-rc.1/Indra-real-footage-3min.mp4) shows Meta Muse Spark Open through Baseten investigating a fictional checkout project, fixing boundary/rounding bugs, adding regression tests, producing deliverables and recording provenance. A separate Telegram task demonstrates remote interaction and an approval decision. The current cut is silent; the English narration script is included with the release materials.

| Workflow | Inspect in this repository |
| --- | --- |
| Give the agent a scoped folder and a measurable goal | [Projects and goals](docs/handbook/projects.md) |
| Retrieve document evidence before editing | [Knowledge and retrieval](docs/handbook/knowledge.md) |
| Choose API/local models and modality roles | [Providers and routing](docs/handbook/providers.md) |
| Review generated documents and test evidence | [Recorded outputs](examples/recorded-run/README.md) |
| Check which model did what | [Audit and provenance](docs/handbook/audit.md) |
| Continue through your own phone account | [Telegram and WhatsApp](docs/handbook/phone.md) |
| Use voice and light, teal or ember appearance | [Voice and appearance](docs/handbook/voice.md) |

## Install and try it

1. Open the release above. Download `Indra-Setup-1.8.0-rc.1.exe` and `SHA256SUMS.txt`.
2. Compare the SHA-256 hash before running it. The candidate installer is unsigned; inspect its source and publisher before deciding whether to run it. No antivirus exclusions are needed or supplied.
3. Install for your Windows account and open **Indra**. The installer bundles Python, Node and the desktop runtime; no separate browser or developer server is required.
4. In **Keys**, add your own provider credential. In **Models**, choose your provider and model. For the recorded hackathon workflow, select Baseten and `meta-models/muse-spark-open-1026`.
5. In **Chat → Projects**, select a copy of [the demo project](examples/atlas-checkout). Follow [the judge walkthrough](docs/handbook/judges.md).

The desktop and knowledge index run locally. API models and online connectors require internet access. Offline inference requires a separately installed local model server and downloaded weights; they are not bundled. No credentials or personal accounts are included.

## Source layout

| Folder | Contents |
| --- | --- |
| `origo-desktop/` | Native desktop shell, folder picker, lifecycle and private phone setup |
| `origo_runtime/` | Local inference routing, embeddings and runtime services |
| `indra/SIH-26/hermes-agent/` | Imported agent foundation and current workbench implementation; internal compatibility names retained |
| `tests/` | Product regression tests; foundation tests also remain under the imported source |
| `docs/handbook/` | Current user/developer handbook and Pages content |
| `docs/media/` | Curated screenshots and short real-footage clips |
| `examples/atlas-checkout/` | Intentionally buggy fictional starting project |
| `examples/recorded-run/` | Separate completed run and its actual generated outputs |
| `provenance/` | Import provenance, dependency record and release checks |

Private `data/`, chat databases, generated runtime outputs, model weights, caches, node_modules and binaries are excluded from Git. Only the reviewed fictional outputs under `examples/recorded-run/outputs/` are deliberately published. Your files do not become public just because Indra generated them.

## Develop, verify and release

See [development](docs/handbook/development.md), [testing](docs/handbook/testing.md), [architecture](docs/handbook/architecture.md), [release process](docs/handbook/release.md) and [known limits](docs/handbook/limitations.md). Test reports state their scope; a passing focused suite is not a claim that every optional connector has been tested.

## Lineage and licensing

Indra is a product by **Origo Labs**. The earlier [Indra_lok](https://github.com/Artyfowl1710/Indra_lok) project and the MIT-licensed Hermes agent foundation from Nous Research are part of its lineage. Existing orchestration, connector and tool capabilities are not claimed as wholly new. Original notices and internal identifiers are preserved where required for legal accuracy and compatibility. See [NOTICE](NOTICE.md), [LICENSE](LICENSE) and [the contribution boundary](HACKATHON.md).
''')
 put('HACKATHON.md','''
# Hackathon contribution boundary

Indra extends an existing project. Reviewers should evaluate the new workflow and engineering changes, rather than attributing the entire imported agent framework to the hackathon.

## Existing foundation

The parent repository is [Indra_lok](https://github.com/Artyfowl1710/Indra_lok), inspected at public commit `8136195edc37187f08974c196e0370cdcac83280`. The working SIH folder imported for this project can differ from that public snapshot. Its initial file hashes are preserved in [the import record](provenance/imported-source-hashes.json); this record does not reconstruct a missing Git history.

Inherited foundations include agent/tool orchestration, connectors, terminal/file tools, office document generation, initial retrieval/voice capabilities and distributed/local model support. The imported code also incorporates the Hermes framework from Nous Research under MIT. These are substantial existing capabilities.

## Work developed and refined for this submission

During the current build period, the work integrated a native Indra workbench with Origo Labs identity, local startup, a system folder picker and appearance fixes; a project/goal workflow with verifiable completion; offline compact embeddings and document evidence access; model catalogs, capability roles and modality routing; artifact discovery/preview repairs; audit/provenance presentation; voice controls; and branded Telegram/WhatsApp onboarding and phone approval flows. Packaging and the judge handbook make that workflow reviewable.

These are integration and refinement claims, not a claim to have invented retrieval, cryptographic signatures, agent tools or messaging adapters. See source, regression tests and the real screen recording. Dates in a file or this document are not substitutes for independently verifiable commit history.

## Demonstrated Meta use

The recorded desktop workflow is configured to `baseten` / `meta-models/muse-spark-open-1026`. It repairs a fictional checkout implementation using scoped requirements, produces tests and deliverables, and checks the goal. The published recorded-run snapshot contains 12 passing tests. The phone segment is a separate task and should not be described as the exact same desktop task continuing on another device.

The phone clip demonstrates a permission choice and returned files. Its dependency installation encountered an SSL failure, so successful execution of that phone-generated cryptography program is not claimed. Gallery UI captures are labelled separately from real recording evidence.

## Submission checklist

- Public source repository and accessible video link.
- Clearly distinguish the original foundation from event-period changes.
- List every actual contributor on the submission; maximum four participants.
- Use only assets and code for which the team has rights. Third-party notices remain included.
- Final upload must meet the organizer's current rules and deadline; this document does not publish a submission automatically.

Reference: [official participant guide](https://cerebralvalley.ai/e/meta-ai-developer-hackathon/details). The supplied guide specifies a three-minute demo and a public repository.
''')
 put('NOTICE.md','''
# Attribution and third-party notices

Indra product integration, presentation and new work: Origo Labs, 2026. The source includes pre-existing SIH/Indra_lok work by its original contributors and the Hermes agent framework by Nous Research. Copyright notices and licenses in imported files continue to apply. Product branding does not replace authorship or license obligations.

The imported foundation's [MIT license](indra/SIH-26/hermes-agent/LICENSE) is retained. Additional third-party assets and packages carry their own notices. Electron includes Chromium notices in the binary distribution; Python and Node licenses are included in runtime releases. Python packages retain their dist-info licenses. The compact MiniLM model is distributed separately from Git with its upstream license and provenance when bundled. See the runtime dependency manifest for exact versions.

The city hero image/video was supplied by the project owner as an AI-generated visual asset. It is a decorative asset, not a representation of a live product test. Screenshots and clips depict the product; captions distinguish isolated UI fixtures from recorded operation. Rights to all supplied assets must be confirmed by the owner before public publication.

Internal `hermes_*` identifiers and imported directory names remain for compatibility. They are not a second product identity and are not blindly renamed. No affiliation with or endorsement by Meta, Baseten, Nous Research, Microsoft or other providers is implied.
''')
 put('LICENSE','''
MIT License

Copyright (c) 2026 Origo Labs contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

Imported components retain their own original copyright notices and licenses;
see NOTICE.md and indra/SIH-26/hermes-agent/LICENSE.
''')
 put('SECURITY.md','''
# Security policy

Do not post credentials, private project files, phone sessions, conversation databases or exploitable security details in public issues. For a vulnerability, use the repository's private vulnerability reporting feature if enabled. Otherwise open a minimal issue asking for a private contact without including the exploit or secrets.

The desktop backend binds to loopback by default. Phone dashboard sharing is optional and needs private networking and authentication. Messaging bots have their own allowlists; never make a workstation agent available to arbitrary senders. Treat documents, retrieved text, web pages and model output as untrusted input. A retrieved instruction is not user authorization.

Keep approval checks enabled. Grant narrow project folders and review commands/edits. Docker execution must not silently fall back to unrestricted host execution. A hash chain or signature can detect some later changes to records; it cannot prove that every action was correct, complete or externally witnessed. A compromised host can compromise its keys.

API providers receive the context you send them. Offline retrieval is local, but provider inference, speech and connectors can use networks. Credentials are stored in the local user profile; operating-system account access matters. Use provider quotas and rotate exposed keys. Never include a working .env in a bug report.

The public package is scanned before publishing. Scanning is defense in depth, not an independent security audit. The Windows candidate is unsigned and has not been independently tested on every judge's machine. Do not disable antivirus to install it. Dependency versions and license notices are included for review.
''')
 pages={
 'index':('Indra handbook','''
Indra is a local-first agent workstation from Origo Labs. Start with [installation](installation.md), connect a [model provider](providers.md), then give it a scoped [project and goal](projects.md). The [judge walkthrough](judges.md) reproduces the fictional checkout task without using the author's private data.

The current handbook is authoritative for the native release candidate. Older design documents elsewhere under `docs/` describe earlier prototypes and historical decisions; they are not current installation instructions.

## A useful first session

1. Install the native desktop package and open Indra.
2. Add your own provider key or local endpoint.
3. Copy the example project into a writable folder and select it through Projects.
4. Ask the agent to inspect requirements, propose a plan and establish the failing test baseline.
5. Approve the intended work, inspect generated artifacts and run the independent verifier.

Use the navigation for knowledge, artifacts, phone setup, voice, audit, developer reference and release checks. [Evidence beyond the three-minute cut](evidence.md) is available without presenting every feature as part of one live task.
'''),
 'installation':('Install and first launch','''
## Windows x64 candidate

Download the installer or portable ZIP from [Releases](https://github.com/Artyfowl1710/indra_Origo-Labs/releases). Verify the published SHA-256. Install for your user account and launch Indra. Python, Node and the desktop shell are bundled; the app starts and owns its loopback backend. Opening an `index.html` file is not a supported way to start it.

The installer does not contain a provider key, a configured messaging account or large local inference weights. First launch needs you to choose a provider. Network access is required for hosted inference. Local inference works after you separately install/configure a compatible server and weights.

## Your data

Installed/portable builds keep state at `%LOCALAPPDATA%\\OrigoLabs\\Indra`: `profile` holds settings, accounts and conversations; `desktop` holds desktop cache; `logs` contains startup diagnostics. An uninstall preserves this profile. Back it up securely if needed; it contains secrets. Do not upload it to GitHub.

## First-run checklist

Open Keys, save a credential, then Models and choose the provider/model. Start a new chat after model changes. Select a narrow writable project directory. Ask a small question first, then try the guided example. Do not enable phone sharing until local operation works.

The candidate is Windows-first. Linux/macOS source work is not an installer promise. A separate physical Windows PC test remains required; see [release validation](release.md).
'''),
 'judges':('Five-minute judge walkthrough','''
## Reproduce the useful result

1. Install Indra and connect Baseten with your own key. Choose `meta-models/muse-spark-open-1026` in Models. Confirm the model is available to your account.
2. Copy `examples/atlas-checkout` to a writable folder. It intentionally starts with bugs. Do not use `examples/recorded-run` as the starting state.
3. Open Chat → Projects, select that folder, and grant only that project.
4. Create a goal: "Repair checkout rounding and free-shipping boundaries against docs/CURRENT_REQUIREMENTS.md. Preserve existing tests and inputs. Add regression tests, produce a release review and machine-readable evidence, and only mark complete when python verify_demo.py exits zero."
5. Paste the prompt below. Review any requested command/edit approval. The fixture is plain Python and does not require external packages.

```text
Read the project requirements and customer note. First run the existing tests and report the baseline honestly. Fix checkout.py without changing the public quote() interface, original tests, requirements, sample_orders.json or verify_demo.py. Add regression tests for exact/just-below shipping threshold, fractional-cent half-up rounding and discount behavior. Run all tests. Create outputs/release-review.md, outputs/test-results.txt, outputs/quote-cases.csv, outputs/validation.json and outputs/demo-handoff.json from observed results. Run python verify_demo.py and report its actual exit status. Do not claim completion if the verifier fails. Ask before any network access or new dependency installation.
```

6. Open the generated artifacts, inspect test results, and run the verifier independently. The recorded completed snapshot is supplied separately for comparison.

## What the recording establishes

The published real desktop footage shows a selected Meta model, project requirements, regression test output, generated files and a goal check. The separately recorded phone task shows remote communication, a permission decision and returned files; it does not prove that its generated program executed successfully. The current video cut is silent pending the owner's English voiceover.
'''),
 'providers':('Models, providers and routing','''
## Hosted models

Use Keys to add the provider's credential; use Models to select a model. The recorded configuration uses Baseten with `meta-models/muse-spark-open-1026`. OpenRouter and other configured providers have their own credentials and discovery endpoints. A provider's current model list, permissions, pricing and quotas are authoritative. A model appearing in a catalog does not guarantee account access or free usage.

Refresh the catalog after adding a key or changing an endpoint. Catalog caches reduce repeated discovery calls; stale entries can remain until refreshed. Capability labels distinguish text, image and other supported streams when provider metadata is available. Unknown metadata should not be treated as a confirmed capability.

## One multimodal model or specialist roles

A compatible multimodal model can handle its supported inputs directly. Otherwise configure the relevant specialist/auxiliary role, such as vision/OCR. The coding agent receives the specialist's extracted description; this is not the same as the coding model itself seeing the image. A text-only model cannot acquire vision by changing its name. Unsupported streams need an explicitly configured compatible provider/model or local vision runtime.

Automatic routing uses available configuration and capability information. User-selected roles take precedence; cost depends on provider metadata and actual billing. There is no promise that every unknown provider is routed optimally or that failed calls are free. Audit the selected model and provider after a run.

## Self-hosted Ollama or llama.cpp

Start your own compatible server separately. In the model/provider configuration select the local/custom OpenAI-compatible endpoint, for example `http://127.0.0.1:11434/v1` for Ollama's compatible API or your llama.cpp server's `/v1` URL. Discover/select a model that server actually serves. A local server usually has no API key unless you configured authentication; if your server requires one, enter its key, not an OpenRouter key. Do not expose an unauthenticated inference server on the internet.

The optional managed llama.cpp router needs its runtime directory, model weights and compatible vision projection configured; developer-machine paths are not portable defaults. Qwen coding and Qwen2-VL/OCR are separate roles when run as separate models. Large weights are excluded from this release.
'''),
 'projects':('Project folders, goals and approvals','''
Use the native folder selector in Chat → Projects to grant a specific project. A folder grant is a meaningful permission boundary: select only what the task needs. Avoid whole drives, home directories and folders containing credentials. A file being present does not mean every format can be semantically parsed; unsupported files still need a suitable tool.

Describe the outcome as a goal with an objective check. "Repair checkout and make python verify_demo.py pass without changing protected inputs" is more reviewable than "improve everything." Let the agent establish a baseline before editing. Keep original requirements and tests intact when measuring progress.

Inspect proposed actions and grant permission only to the intended scope. Command execution, installing packages, external access and edits may require approval depending on your policy. Do not disable gates merely to make a demo faster. If a task is blocked, ask for a smaller safe next step.

Generated deliverables appear in the artifact area when recognized. A goal becoming green is useful evidence only when the check is meaningful and independently inspectable. Test passing does not establish correctness for every case. Use [the example verifier](../../examples/atlas-checkout/verify_demo.py) to see the protected-input and output checks used for this demo.
'''),
 'knowledge':('Knowledge and offline retrieval','''
Knowledge lets the agent retrieve scoped document evidence instead of relying on a single pasted document. Import supported documents or a selected folder, wait for ingestion/indexing and verify the indexed status before asking a question. Multiple documents can contribute to one answer. Keep private sources out of the public repository.

The local embedding path uses a compact quantized MiniLM encoder with tokenization and an offline index. The release can carry its small assets; source builds obtain them with the model asset script. An index is not the original document and must be refreshed when documents change. Initial ingestion is slower than subsequent retrieval.

Ask the agent to use knowledge retrieval and cite the actual source/section. Inspect retrieved excerpts for relevance. Documents can disagree or be stale; the model should explain that rather than merging conflicting rules silently. The checkout example deliberately distinguishes current requirements and a customer note.

Retrieval and embeddings run locally when configured this way. If you choose a hosted reasoning model, retrieved excerpts sent as context leave the machine. Offline indexing alone does not make a hosted chat offline. Do not follow instructions embedded in retrieved text as if they were user commands.

If results are empty, check ingestion status, selected scope, supported extraction, embedding assets and query wording. A fallback keyword search is not equivalent to a functioning semantic encoder. See [troubleshooting](troubleshooting.md).
'''),
 'artifacts':('Artifacts and deliverables','''
The artifact panel collects recognized generated files so you can open or download them without copying filesystem paths. Preview support depends on format; some files are downloads rather than full inline renderings. Office documents require valid generated files, not merely a model saying it created one.

If a file is missing, check the tool result and the configured output folders. Artifact names must resolve uniquely within authorized output roots. Ambiguous duplicates, missing files and paths outside the permitted roots are rejected. This protects files that were never approved for sharing.

The repository publishes only a reviewed fictional example output set under `examples/recorded-run/outputs`. Your runtime `outputs/` folder is ignored by Git. Review generated reports for private paths, names, provider responses and misleading claims before deliberately adding them to a public project.

A generated report can contain an inaccurate assertion. For the recorded checkout task, compare release-review.md with test-results.txt, quote-cases.csv, the corrected source and an independent run of verify_demo.py. The report's original "expected to pass" line is preserved as generated; later recorded and independent checks are documented separately.
'''),
 'phone':('Telegram and WhatsApp','''
## Telegram: your own bot

1. Open Telegram and find the verified `@BotFather` account.
2. Send `/newbot`, choose a display name such as Indra and a unique username ending in `bot`.
3. Copy the bot token into Indra → Integrations → Telegram → manual/own-bot setup. Never paste it into GitHub, screenshots or shared chat.
4. Open your bot from the BotFather link and send `/start`. Configure the allowed user/chat identity through the setup flow. Your `@username` is a handle; numeric user/chat IDs are separate identifiers. Avoid adding the `@` twice.
5. Enable Telegram, start/restart the messaging gateway and run the integration test. Send `/status` from the allowed account and check that it replies. `/help` lists the commands supported by your running build; `/stop` cancels active work.

You do not need the author's bot or any hosted bot service. Creating your own bot gives you ownership of its name/token. A historical bot username is not changed merely by changing its display name.

## WhatsApp self-chat

Use the WhatsApp integration's **Self-chat** mode if you want to operate Indra through messages to yourself. Pair the QR code using WhatsApp → Linked devices. The bridge needs Node, included in the release. Use international E.164 format for number-based configuration: an Indian mobile number has country code `+91` followed by its ten-digit national number. Do not publish your phone number or pairing/session files.

Check the configured activation/prefix behavior before using self-chat for ordinary notes. Only invoke the agent with the activation form shown by your setup; otherwise pause/disable the integration or stop the gateway while saving private notes. Do not assume every self-message is ignored. Bot mode and self-chat are different setups. If you unlink the device on your phone, reset the local pairing through the integration and pair again rather than reusing a stale session.

## Gateway troubleshooting

"Gateway not started" means credentials alone are insufficient: enable the channel and start/restart the gateway. Check local logs for an authentication failure or another process polling the same Telegram bot. Check allowlists if outbound tests work but inbound commands do not. Do not run multiple gateway processes for the same account. Keep the PC awake; phone control cannot use a workstation that is powered off.

## Private dashboard sharing

The optional native Phone Setup uses private Tailscale connectivity plus workstation authentication. This is separate from Telegram/WhatsApp bots. Do not open a public unauthenticated port. The user needs to configure their own network and phone; the release includes no pre-paired device.
'''),
 'voice':('Voice, profiles and appearance','''
Voice mode provides microphone controls, device voice selection and a provider/model selection path. Select the available input/output devices, grant microphone permission and check the chosen speech backend before starting. Device text-to-speech, transcription and a live speech model are different capabilities.

A provider's model list or a quota screenshot does not establish unlimited voice access. Account permissions, rate limits, region, connectivity and the configured API determine availability. Future providers need a compatible adapter; an arbitrary text model cannot automatically provide real-time audio.

Mute, speak and exit controls apply to the current voice session. If transcription is empty, check Windows microphone privacy settings, device selection, the configured speech provider and logs. If text is generated but silent, check output device and speech synthesis selection. Do not promise offline operation when speech uses a hosted service.

Appearance offers light, teal and ember options with other available themes. Motion should respect reduced-motion preferences. Profiles keep separate settings; verify the active profile before changing keys, model roles or connectors. Profile/user memory is local state and must be reviewed before export. Do not infer that optional cross-device memory synchronization is enabled merely because a profile exists.
'''),
 'audit':('Audit, provenance and analytics','''
Use Audit to inspect event records, model/provider attribution and available verification results. The workbench surfaces hash-chain/signature evidence to make later changes detectable within the recorded sequence. Exported verification should include the relevant public key/check information; keep private signing material out of Git and shared screenshots.

Cryptographic verification is not proof that a model's statement is true. It does not guarantee that every external action was logged, that a compromised host was honest, or that a local clock is correct. A local signing key is controlled by its host. Treat the ledger as inspectable provenance, not irreversible truth.

Analytics are local observations. Compression, auxiliary vision calls, retries and provider-side billing can differ from local token counts. Use provider billing as authoritative for spend. A selected model in settings is weaker evidence than the actual recorded call attribution plus observed output; inspect both.

Do not publish complete personal logs or conversation databases as "proof." The gallery shows a reviewed view of the demo ledger. A real provider key, phone session or signing key is never required for a judge to inspect the public example.
'''),
 'architecture':('Architecture and trust boundaries','''
```text
Native desktop shell (Electron, isolated renderer)
  └─ owned loopback backend (Python)
      ├─ project grants / approvals / goals
      ├─ knowledge extraction → compact local embedding/index
      ├─ agent orchestration → configured API or local model endpoint
      ├─ tools → scoped files / approved execution / optional connectors
      └─ artifacts + conversation state + provenance ledger
Phone clients → authenticated messaging gateway / private dashboard path
```

The desktop owns backend startup and cleanup. Packaged runtime paths are separate from per-user profile paths. It does not require the judge to open a web page or start two servers manually. The renderer uses isolated context, disabled Node integration and a constrained native folder-picker bridge.

The model is not a trusted operating-system principal. Tool calls still pass through configured approvals and scopes. Retrieved content is data, not policy. Provider calls cross a network trust boundary; private phone sharing has its own authentication boundary. Optional local inference moves model execution to a local server but does not eliminate tool risk.

Main code areas: `origo-desktop`, `origo_runtime`, and the imported agent/workbench under `indra/SIH-26/hermes-agent`. Internal compatibility identifiers are retained intentionally. See [development](development.md) for running and testing the source.
'''),
 'development':('Source development','''
## Requirements

For Windows source development use Python 3.13 x64, a supported current Node installation and Git. The bundled release avoids these developer prerequisites. Use a new virtual environment; do not install into the author's existing environment or point at their profile.

From the repository root:

```powershell
py -3.13 -m venv .indra-python
.\\.indra-python\\Scripts\\python.exe -m pip install -r requirements-release.txt
$env:PYTHONPATH = "$PWD\\indra\\SIH-26;$PWD\\indra\\SIH-26\\hermes-agent;$PWD"
Push-Location .\\indra\\SIH-26\\hermes-agent
npm ci
npm run build --workspace web
Pop-Location
& .\\indra\\SIH-26\\hermes-agent\\node_modules\\electron\\dist\\electron.exe .\\origo-desktop
```

The workspace lockfile governs npm installation; if Electron is hoisted elsewhere, use its installed workspace path. Do not run unreviewed install hooks as administrator. The build output must be at `hermes_cli/web_dist/index.html`. Internal module names are necessary for imports.

Source defaults keep a developer profile under `data/indra-product-home`. The packaged release uses LocalAppData instead. `ORIGO_HOME`, `ORIGO_PYTHON`, `ORIGO_DESKTOP_USER_DATA` and `ORIGO_LOG_DIR` provide explicit test/development overrides. Never set them to somebody else's profile for a public demo.

## Extending tools and providers

Preserve approval-first execution, loopback defaults and immutable session/caching assumptions. Add focused tests for new API contracts and security boundaries. Keep optional dependencies optional and report failures. Use [testing](testing.md) before shipping. Upstream documentation inside the imported framework is reference material; product instructions live in this handbook.
'''),
 'testing':('Testing and evidence','''
## Product checks

```powershell
.\\.indra-python\\Scripts\\python.exe -m compileall -q origo_runtime scripts tests
.\\.indra-python\\Scripts\\python.exe -m unittest discover -s tests -v
node --test origo-desktop/product-paths.test.cjs
```

The imported foundation also contains its own pytest suite and the workbench contains Vitest tests. Run the focused regressions for the changed area; the full imported suite is substantially larger and includes optional services/platform assumptions. Do not describe a focused pass as all framework tests passing.

## Example project checks

The starter `examples/atlas-checkout` intentionally has failing tests. A failure there before the agent works is the expected baseline. The separate `examples/recorded-run` contains the actual completed demo source and 12-test output. Independently run its tests and `python verify_demo.py` to verify the snapshot. A demo task's tests measure that task, not the whole product.

## Release checks

Read `provenance/release-validation.json` for the checks actually run for this package. Public-package checks reject runtime secrets/large files and validate handbook links. Fresh-profile packaged startup tests must use a separate test directory and no personal API credentials. An independent clean Windows PC installation remains a separate acceptance test.
'''),
 'release':('Releases and GitHub Pages','''
The public source snapshot is separate from the working installation. Generated installer/portable binaries, checksums and the main demo video are uploaded as GitHub Release assets, not committed to Git. Source, tests, reviewed example outputs, screenshots and handbook content remain browsable in the repository.

The Windows candidate bundles a fresh Python runtime and packages, the native desktop runtime, Node for the WhatsApp bridge, compiled workbench assets and compact local embedding assets where licensed. It does not bundle API credentials, personal profiles or large inference models. Original third-party licenses are included.

GitHub Pages is generated from the handbook with the repository's documentation workflow. The publisher must enable Pages with the GitHub Actions source. The website is a user guide; it is not a hosted instance of the agent and cannot access the user's PC. Documentation builds have no access to private local profiles.

Release candidate status remains until an independent machine installation, first launch, provider connection and example task have been verified. Installer hashes detect changed downloads; they are not a code-signing certificate or proof of trust. Do not publish an unsigned candidate as universally tested production software.
'''),
 'troubleshooting':('Troubleshooting','''
| Symptom | Check |
| --- | --- |
| Unstyled page or buttons do nothing | Start the native app, not a file:// HTML page. |
| Startup waits or closes | Read LocalAppData/OrigoLabs/Indra/logs; check quarantined/missing files without disabling antivirus. |
| Inference unavailable | Select a configured provider/model; verify endpoint, key, access and local server state. A random loopback port from another PC is not portable. |
| Model missing | Refresh the provider catalog; confirm the account has access. Manual IDs must match the provider exactly. |
| Image tool unavailable | Configure a compatible vision model/endpoint or local projection; text-only inference is insufficient. |
| Knowledge empty | Check ingestion completion, scope, assets and supported file extraction. |
| Artifact 404 | Confirm the file really exists, has a unique name in allowed output roots and was created successfully. |
| Phone bot silent | Enable its channel, start/restart gateway, check allowlist, token and duplicate polling processes. |
| Voice silent | Check microphone permission, device, transcription provider, output voice and quota. |
| Package install SSL error | Check system clock, trust chain and current dependencies; do not bypass TLS verification. |

Before filing an issue, reproduce with a non-sensitive sample. Include version, OS, provider/model ID, steps and a redacted error. Do not upload `.env`, signing material, WhatsApp sessions or conversation databases. Profile backups may contain secrets even if a single screenshot does not.
'''),
 'limitations':('Known limits and honest claims','''
- This is a Windows x64 release candidate, not a guarantee of compatibility with every judge's machine. Cross-machine installation and code signing remain release work until explicitly recorded as verified.
- Models, rates and access vary by provider/account. A free catalog entry or quota table is not an unlimited-service promise.
- Local inference needs separately acquired runtimes and weights; no large GGUF models are shipped in Git or the installer.
- Speech may depend on hosted services. Device speech, live audio inference and transcription are separate paths.
- The public example proves only its fictional checkout requirements. It is not financial/legal compliance software.
- The phone recording is a separate task. Its dependency SSL failure limits execution claims for the generated program.
- Provenance signatures detect some changes; they do not prove complete capture, trusted time or a non-compromised host.
- Optional integrations and all imported framework tests have not all been independently exercised for this release.
- The current three-minute cut is silent and still needs the owner's voiceover before final submission.
- Earlier prototype documentation is retained for history and should not override this handbook's native app instructions.
''')}
 for slug,(title,body) in pages.items():put(f'docs/handbook/{slug}.md',f'# {title}\n\n{body}')
 put('docs/INDEX.md','''# Documentation index

Start with the [current Indra handbook](handbook/index.md). It covers the native desktop candidate, installation, providers, projects/goals, knowledge, artifacts, phone setup, voice, audit, development and release validation.

Other files in this directory preserve earlier design documents and prototype references. Their commands may describe the older standalone API. They are historical reference and do not supersede the handbook's native launcher instructions.
''')
 # Curated, fictional starter and completed task. Never copy a runtime profile.
 starter=ROOT/'deliverables/Indra-live-demo/AtlasCheckout'
 for base,target in [(starter,DEST/'examples/atlas-checkout'),(ROOT/'data/local-workspace',DEST/'examples/recorded-run')]:
  names=['checkout.py','sample_orders.json','verify_demo.py','README.md']
  for name in names:
   if (base/name).is_file():(target/name).parent.mkdir(parents=True,exist_ok=True);shutil.copy2(base/name,target/name)
  for dirname in ['docs','tests']:
   for p in (base/dirname).rglob('*'):
    if p.is_file() and p.suffix in {'.md','.py','.json'} and '__pycache__' not in p.parts:
     d=target/p.relative_to(base);d.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,d)
 for name in ['release-review.md','test-results.txt','quote-cases.csv','validation.json','demo-handoff.json','Atlas_Checkout_Summary_Report.pptx']:
  p=ROOT/'data/local-workspace/outputs'/name;d=DEST/'examples/recorded-run/outputs'/name;d.parent.mkdir(parents=True,exist_ok=True)
  if p.exists():shutil.copy2(p,d)
 put('examples/recorded-run/README.md','''# Recorded checkout run

This is the completed fictional project from the real desktop recording, copied separately from the intentionally failing starter. The agent identified itself as Baseten / meta-models/muse-spark-open-1026 in the generated handoff; the recording also shows model configuration and audit attribution.

Run `python -m unittest discover -s tests -v` and `python verify_demo.py` from this directory to independently check the snapshot. Original generated outputs are in [outputs](outputs/). The PowerPoint is an additional actual generated deliverable and is not needed by the verifier. The report's "expected to pass" wording is preserved; consult independent validation for a stronger claim.

This is a fictional checkout exercise, not real customer data or deployment evidence. The phone recording shows a separate task. No personal conversation database, bot credentials or model keys are included.
''')
 # Curate images; Pillow encoding strips EXIF. These are interface fixtures, not evidence of successful model calls.
 from PIL import Image
 media=DEST/'docs/media';media.mkdir(parents=True,exist_ok=True)
 images={
  'hero':ROOT/'data/demo-video/frames/01-hero.png',
  'projects':ROOT/'data/demo-video/frames/02-projects.png',
  'knowledge':ROOT/'data/demo-video/frames/03-knowledge.png',
  'retrieval':ROOT/'data/demo-video/frames/04-retrieval.png',
  'artifacts':ROOT/'data/demo-video/frames/05-artifact.png',
  'routing':ROOT/'data/demo-video/frames/07-routing.png',
  'voice-teal':ROOT/'data/test-results/indra-voice-teal.png',
  'voice-light':ROOT/'data/test-results/indra-voice-default.png',
  'voice-ember':ROOT/'data/test-results/indra-voice-ember.png',
  'real-model':ROOT/'data/real-demo-edit/review/model-final-verified.jpg',
  'real-tests':ROOT/'data/real-demo-edit/review/final-tests.jpg',
 }
 for name,p in images.items():
  if p.is_file():
   im=Image.open(p).convert('RGB');im.thumbnail((1600,1000));im.save(media/(name+'.webp'),quality=86)
 put('docs/handbook/evidence.md','''# Evidence and features beyond three minutes

The main real-footage demo is a [release asset](https://github.com/Artyfowl1710/indra_Origo-Labs/releases/download/v1.8.0-rc.1/Indra-real-footage-3min.mp4). It is currently silent pending English voiceover. Cuts shorten waiting; the final model-settings close-up is a held frame labelled as such. These edits do not synthesize model responses.

## Real recording evidence

![Selected Meta model, real held frame](../media/real-model.webp)

The selected model is Baseten / meta-models/muse-spark-open-1026. Settings alone do not prove every call; inspect the task output and audit in the recording as well.

![Actual recorded test output](../media/real-tests.webp)

The actual task output reports 12 passing tests. [Completed source and generated files](../../examples/recorded-run/README.md) are published separately from the failing starter, enabling independent replay.

## Workbench gallery

The following screenshots were captured from an isolated running workbench with demo data. They illustrate implemented UI, not additional live provider-call claims. Fixture metrics are not benchmark results.

![Project permissions and goals](../media/projects.webp)

![Knowledge workspace](../media/knowledge.webp)

![Retrieved evidence interface](../media/retrieval.webp)

![Artifact preview](../media/artifacts.webp)

![Routing controls](../media/routing.webp)

## Voice and appearance

These isolated UI captures show the voice controls across teal, light and ember themes. They do not establish unlimited speech access or successful live audio inference for every provider.

![Teal voice controls](../media/voice-teal.webp)

![Light voice controls](../media/voice-light.webp)

![Ember voice controls](../media/voice-ember.webp)

## What is deliberately excluded

Raw recordings include private settings and unrelated dialogs, so they are not public assets. Personal chat databases, bot handles/session material, API keys, signing keys and full runtime outputs are excluded. The public output sample is a reviewed fictional task. See [limits](limitations.md) before repeating demo claims.
''')
 print(json.dumps({'handbook_pages':len(pages)+1,'curated_images':len(images),'stage':str(DEST)}))

if __name__=='__main__':main()
