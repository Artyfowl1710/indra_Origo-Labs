# Contributing to Indra Setu

Bug reports, installation feedback, documentation fixes, and code contributions are welcome. Start with the [documentation index](docs/INDEX.md), [architecture guide](docs/ARCHITECTURE.md), and [security guide](docs/SECURITY_AND_PERMISSIONS.md). The active desktop code is in `origo-desktop/`, the shared runtime is in `origo_runtime/`, and the imported Hermes integration is in `indra/SIH-26/hermes-agent/`.

## Report a problem

Search [existing issues](https://github.com/Artyfowl1710/indra_Origo-Labs/issues) first. Include the release or commit, operating system, steps to reproduce, expected result, and observed result. For model problems, include the provider or local server, model name, and relevant hardware. Use a small fictional project when possible.

Remove credentials, account identifiers, personal content, and local paths from logs and screenshots. Report vulnerabilities through [SECURITY.md](SECURITY.md).

## Make a change

Keep each pull request focused on one problem. Preserve loopback defaults, project-folder scopes, approval checks, and Docker isolation. Treat documents, retrieved text, web pages, and model output as untrusted input. Keep optional integrations optional and report unavailable services clearly.

Dependency changes need matching lockfile updates and runtime validation. Update documentation and tests for changed behavior. Preserve upstream notices and compatibility identifiers when changing the imported Hermes integration. The [attribution record](NOTICE.md) describes the existing foundation.

## Check the change

Use Python 3.13, Node.js 22, and the pinned dependencies from `requirements-release.lock.txt`. From a fresh virtual environment, run the same checks as the Windows CI workflow:

```powershell
py -3.13 -m venv .indra-python
.\.indra-python\Scripts\python.exe -m pip install -r requirements-release.lock.txt
.\.indra-python\Scripts\python.exe -m compileall -q origo_runtime scripts tests
.\.indra-python\Scripts\python.exe -m unittest discover -s tests -v
node --test origo-desktop/*.test.cjs
```

The CI workflow runs on Windows. The manual Windows candidate workflow creates a downloadable build artifact; it does not publish a GitHub release. Mark checks you could not run and explain why. Never claim an unrun check passed.

In the pull request, explain the problem, the user-visible or compatibility impact, and the checks you ran. Keep `.env` files, runtime profiles, signing keys, messaging sessions, model weights, and personal documents out of the patch.
