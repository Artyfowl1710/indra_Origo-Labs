# Contributing to Indra

Bug reports, installation testing, documentation fixes and code contributions are welcome. Start with the [development guide](docs/handbook/development.md) and [architecture](docs/handbook/architecture.md). The native desktop entry point is `origo-desktop/`, and the root `app/` package contains the earlier standalone API.

## Report a problem

Search [existing issues](https://github.com/Artyfowl1710/indra_Origo-Labs/issues) first. A useful report includes the release or commit, operating system, steps to reproduce, expected result and observed result. For model problems, include the provider or local server, model name and relevant hardware. A small fictional project is easier to investigate than a full private workspace.

Remove credentials, account identifiers and personal content from logs and screenshots. Report vulnerabilities through [SECURITY.md](SECURITY.md).

## Make a change

Keep each pull request focused on one problem. For larger changes, describe the use case and intended approach in an issue so others can comment before implementation.

Use a fresh test profile. Preserve loopback defaults, project folder scopes, approval checks and Docker isolation. Treat documents and model output as untrusted input. Add regression coverage for changes to permissions, paths, output limits, concurrency or other API contracts. Optional integrations should remain optional and report unavailable services clearly.

Dependency changes need matching lockfile updates and runtime validation. Model compatibility reports should identify the path actually tested. Check appearance changes in light, teal and ember themes, including keyboard access and readable contrast.

Keep the product name Indra, by Origo Labs. Preserve upstream notices and compatibility identifiers, and explain which work is inherited. The [attribution record](NOTICE.md) and [development history](HACKATHON.md) describe the existing foundation.

## Check the change

From the repository root, use Python 3.13 and the pinned release dependencies used by CI. In a fresh virtual environment, install them and run the same checks as the `Product checks` workflow:

```powershell
py -3.13 -m venv .indra-python
.\.indra-python\Scripts\python.exe -m pip install -r requirements-release.lock.txt
.\.indra-python\Scripts\python.exe -m compileall -q app scripts tests
.\.indra-python\Scripts\python.exe -m unittest discover -s tests -v
.\.indra-python\Scripts\python.exe scripts/validate_extensions.py
node --test origo-desktop/product-paths.test.cjs
node --check app/static/app.js
.\.indra-python\Scripts\python.exe scripts/check_public_package.py
.\.indra-python\Scripts\python.exe scripts/build_handbook.py
Push-Location .\examples\recorded-run
..\..\.indra-python\Scripts\python.exe verify_demo.py
Pop-Location
```

The workflow runs on Windows; use a Windows environment for the closest local match. Run focused imported-framework or workbench tests when changing those areas, and consult the [testing guide](docs/handbook/testing.md) for documentation and release checks. The starter checkout example has intentional failing tests; do not treat those as product regressions.

In the pull request, explain the problem, the user-visible or compatibility impact, and the checks you ran with their results. Mark checks you could not run and why; never claim an unrun check passed. Update directly related documentation and tests, explain dependency or lockfile changes, and describe substantial AI assistance and how you verified it. Keep `.env` files, runtime profiles, signing keys, messaging sessions, model weights and personal documents out of the patch.
