# AutoStation

An automation platform with a **per-user runtime**, the existing **GitHub Pages application and registry**, and
**reviewed GitHub/GitLab release workflows** (dev → pilot → broad, pause and rollback). GitHub is the primary
product path; GitLab remains supported. No additional shared control-plane service is required.

The existing Fleet admin now prepares reviewed automation metadata/schedule changes and named event-chain pipelines.
Optional registry operator policies scope provider identities to operations and targets. Local Studio keeps saved design
sessions, deterministic Python/Node templates and bounded local source import/edit/export, with generated GitHub validation workflows. Install menus offer
Windows/macOS per-automation choices backed by release metadata; macOS downloads stay unavailable until a matching
signed installer has actual qualification evidence. Existing Windows development downloads remain available.

Local connection references/defaults, exact-run cancellation, onboarding planning and
offline recovery now integrate with those same source, registry and runtime paths.
Authenticated device telemetry, per-user logging enrollment, public aggregate/private
local fleet views, durable pipeline conditions/mapping and reviewed approval gates
use those same contracts. Local authoring adds bounded recorder/test jobs, passive
PNG assets and immutable team ZIP handoff. See the
[integration map](docs/INTEGRATION_MAP.md) for contracts and supported limits.

See [product usage](docs/GITHUB_PRODUCT.md) and [shipping status](docs/SHIPPING_STATUS.md) for the exact behavior,
validation evidence and remaining native-installation checks. These changes do not by themselves qualify every automation
or installer for production. Signing identities can be added later; start with the
[unsigned development release guide](docs/DEVELOPMENT_RELEASE.md).

> Design rationale: [`docs/assessment.html`](docs/assessment.html) (open in a browser). Contracts between components:
> [`docs/SPEC.md`](docs/SPEC.md). Start building automations: [`docs/GETTING_STARTED.md`](docs/GETTING_STARTED.md).

## What is in this repo

```
components/
  wrapper-core/          Python, stdlib-only. Bootstrapper + run lifecycle: Task Scheduler/startup-folder persistence,
                         self-heal & updates, kill-switch, maintenance windows, item telemetry, intelligent retry,
                         LLM seam (broker, safeguards, schema+retry), run synopsis, endpoint feedback, dev-assist CLI.
  execution-framework/   Node. Playwright(+Edge) · CDP · MCP server · site adapters · headless HTTP/cert client ·
                         LLM Pattern 3 (selector self-healing) · Pattern 4 (agent loop) · Node SDK mirroring wrapper-core.
  automation-builder/    CI image (internal containeryard), NSIS installer template + generator, DPAPI/Credential-Manager
                         scripts, signing, deterministic packaging, versioned Jinja2 prompt library, GitLab CI templates.
  automation-logging/    Write-only ingest (unique-ref push), analytics, compliance signals (MISSED/SILENT/SLOW/HUNG/…),
                         LLM error diagnosis, alerting (Jira/webhook/email/GitLab), triggers, static dashboard.
  automation-registry/   manifest.yaml + schema + operator CLI (promote/pause/rollback/…) + Pages portal:
                         catalog, installers, fleet admin panel (MR/pipeline generator), governance, compatibility.
  automations/           hello-world (test) · invoice-router (headless + LLM patterns 1&2) ·
                         (published: certification-site; reference examples live in components/examples)
tools/                   new_automation.py scaffolder · test_all.py · e2e_demo.py · compat_smoke.py
docs/                    SPEC · AUTOMATION_STANDARD · GOVERNANCE · RUNBOOKS · SECURITY · API reference · getting started
```

For GitLab deployments each `components/*` directory can be its own project (each carries its own `.gitlab-ci.yml`;
`git subtree split --prefix=components/<name>` gives you the history-preserving split).

## Download the installer (real `.exe`, no admin, nothing to install first)

**[automation-certification-site-setup.exe](https://github.com/devpatel135/AutoStation/releases/download/installers-latest/automation-certification-site-setup.exe)**
· [sha256](https://github.com/devpatel135/AutoStation/releases/download/installers-latest/automation-certification-site-setup.exe.sha256)
· [install page](https://devpatel135.github.io/AutoStation/install/automation-certification-site.html)

The installer bundles Python, wrapper-core, a Node runtime with Playwright and the automation, registers its schedule, and runs it.
It opens `https://develop.deloitte.com/ai-season-of-certifications#subpage/res`, clicks the `devpatel@deloitte.com` Microsoft account
tile and stops. Every run is logged and every run/sign-in checks GitHub for a newer version (self-heal). One-time setup for live
dashboards: [`docs/LIVE_LOGGING.md`](docs/LIVE_LOGGING.md).

Unsigned builds trigger Windows SmartScreen ("More info → Run anyway"); compare the SHA-256 first. Install center with per-automation
pages: https://devpatel135.github.io/AutoStation/install/ . Troubleshoot any machine: `python -m wrapper_core doctor`.
Replacing UiPath? Start at [`docs/UIPATH_PARITY.md`](docs/UIPATH_PARITY.md) and [`docs/UIPATH_MIGRATION.md`](docs/UIPATH_MIGRATION.md); `python tools/amx.py help` lists every developer/operator command.

## Quick tour (no installs beyond Python)

```bash
python -m pip install -r requirements-test.txt
python tools/test_all.py                                   # all suites
python tools/e2e_demo.py --out e2e-out                     # whole platform end to end → e2e-out/public/index.html
python -m wrapper_core dev components/examples/automation-hello-world --param simulate=network
python tools/new_automation.py automation-my-thing --description "…" --owner me-team@example.com
```

`tools/e2e_demo.py` builds real packages, a real registry, installs and runs automations through the production run
lifecycle (offline: dir transport + mock LLM), ingests the logs, computes compliance signals, diagnoses failures, builds the
dashboard + portal, and runs the notifier automation over the resulting `signals.json`.

## Architecture in one picture

```
 ┌──────────── GitLab (control plane, no new server) ────────────┐
 │ registry (Pages): catalog · installers · admin · manifest.yaml │◀── MR approval = governance gate
 │ logging (CI): ingest → analytics → LLM diagnosis → alerts → Pages dashboard                   │
 └─────────────▲───────────────────────────────▲─────────────────┘
               │ read-only token                │ write-only push of unique refs
 ┌─────────────┴────────── VDI session (per user, %LOCALAPPDATA%\AUTOMAGIX, no admin) ───────────┐
 │ Task Scheduler + Startup maintenance script → wrapper-core                                    │
 │   self-heal · kill-switch · retry · item telemetry · run synopsis · broker ──▶ internal LLM    │
 │   └─ runs automation payload (Python / Node / PowerShell) on execution-framework              │
 └────────────────────────────────────────────────────────────────────────────────────────────────┘
```

## CI on GitHub

`.github/workflows/`: **ci.yml** (all Python suites on Windows+Linux, Node syntax + tests, end-to-end walkthrough),
**installer-dev.yml** (manual: builds an unsigned dev-ring NSIS installer on a Windows runner), **pages-demo.yml** (manual:
publishes the demo dashboard + portal to GitHub Pages). Production pipelines for GitLab live in each component's `.gitlab-ci.yml`.

## Status and honesty

See [`docs/SECURITY.md`](docs/SECURITY.md) (*Known gaps*) and [`docs/VERIFY_IN_YOUR_ENVIRONMENT.md`](docs/VERIFY_IN_YOUR_ENVIRONMENT.md).
In short: CI exercises the Python platform (Windows + Linux, 3.9/3.12), the Node framework tests, the end-to-end walkthrough, and a real NSIS
build with a silent install/run/uninstall smoke test on a Windows runner. The Dockerfile, GitLab CI files, code signing, a real browser
run and your LLM endpoint still need one verification pass in your environment.
