# AutoStation: existing capabilities and path to a standalone team product

> **Scope update:** The user's final direction preserves the existing GitHub Pages application, theme, registry and GitHub/GitLab release workflows. Per-automation Windows/macOS installers are the required delivery model. The shared-service/database architecture proposed below is superseded; it is not the implementation direction. Permissions use provider identity, branch review and the optional registry operator policy. See [current product usage](docs/GITHUB_PRODUCT.md) and [shipping traceability](docs/SHIPPING_STATUS.md) for implemented behavior, tests and outstanding qualification. The original assessment remains below so its unfinished requirements are visible.

## Purpose and scope

This review answers the requests to assess the existing repository, identify what remains before other teams can operate the product themselves, and create a practical completion plan. The goal is to preserve the substantial implementation already present.

Reviewed checkout: `2561d2b`, cloned from `devpatel135/AutoStation`. Source repository: `devpatel135/AutoStation`. Relative code references below refer to that checkout. This is a repository assessment, not a certification of deployed infrastructure or an exhaustive security audit. Code existence, unit test coverage, deployed functionality, and usability by an independent team are different forms of evidence.

Target outcome: a team can install and configure AutoStation on macOS or Windows, establish its users and permissions, create or import automations, test them, publish approved versions, schedule and chain them, inspect results, handle failures and approvals, and maintain the installation without the original developer operating GitHub workflows for them. The install control must offer a dropdown with macOS and Windows labels and their logos, backed by actual supported installers.

## Overall assessment

AutoStation already contains a substantial automation platform foundation. The remaining work is predominantly product integration, shared team state and access control, completion of authoring and orchestration workflows, and production validation. Rebuilding the runtime, browser framework, activity library, registry operations, installer generators, analytics, or alerting would discard useful work.

It currently fits an engineering-operated Windows automation platform better than a self-contained application that any team can administer. The current site is explicitly a static application, Studio is explicitly a local single-user development tool, and many management actions are recipes or GitHub/GitLab operations. Putting these interfaces in one window would improve navigation but would not supply the missing persistence, authorization, or execution semantics.

Do not give the repository a percentage-complete score: the engine is materially further along than the team-management product, and the size of the remaining work depends on the supported workflows.

## 1. What already exists, and what to do with it

| Area | Existing implementation | Shipping assessment and treatment |
|---|---|---|
| Execution lifecycle | `components/wrapper-core/wrapper_core/runner.py`, `lifecycle.py`, `runctx.py`: subprocess execution, run records, timeout/watchdog handling, locks, retries and run outcomes | **Keep and integrate.** Put an application-facing service boundary around the existing lifecycle rather than writing another runner. Verify cancellation and recovery end to end. |
| Scheduling | `scheduler.py`, `schedule.py`: Windows Task Scheduler registration, startup maintenance, schedule slots, calendars and parameters | **Keep.** Add schedule editing, validation, previews and ownership in the product. Establish one schedule authority per automation so local tasks and future shared scheduling cannot both dispatch the same occurrence. |
| Installation and updates | NSIS bundled automation installer, separate platform installer builder, automation dropper, uninstall, embedded runtimes and self-heal | **Keep and complete delivery.** The installer foundations exist; a published automation installer is different from a complete authoring/management product installer. |
| Artifact integrity | `selfheal.py`, `trust.py`, signing tools, hashes, immutable package handling, registry signatures and sequence checks | **Keep and enforce.** Make trust configuration required for production distribution; test key rotation and recovery. |
| Browser automation | `components/execution-framework`: Playwright/Edge integration, CDP, MCP, adapters, selector resilience and constrained agent execution | **Keep.** Integrate browser setup, recording, parameterization, validation, test runs and debugging into the authoring workflow. |
| Recorder | `bin/amx-record.js`, `amx-codegen.js`, `lib/recorder.js`, recorder tests | **Keep.** This is an existing capability, not a missing recorder. What remains is a supported UI path from recording to an editable, tested and published automation. |
| Activity library | `wrapper_core/activities`: files, Excel, HTTP, mail, databases, Windows UIA, PDF, credentials, connectors, queues, approvals and image/OCR hooks | **Keep.** Expose supported operations and configuration in the product. Document/install optional dependencies and validate platform-specific integrations. |
| Authoring assistance | `assist.py`, context assembly, prompt templates, scaffold tools, Python and transactional templates | **Keep.** Connect these into the project lifecycle. Generated boilerplate still requires business logic; it is not a completed automation. |
| Studio | `components/automation-studio`: browser wizard, design chain, clarification flow, contract generation and scaffolding bridge | **Complete.** Real UI and logic exist. Persistence, existing-project editing, complete configuration transfer, testing, publishing and integration with fleet management remain. |
| Registry and governance | `automation-registry/registry/ops.py`, validation/schema, CLI, promotion, rollback, pause/resume, decommissioning and provider integrations | **Keep.** Reuse its validation and operations behind authorized application commands. |
| Catalog | Manifest catalog and generated install/detail views | **Keep and complete.** Add product-managed creation, editing, ownership, archiving and access scopes. Repair placeholder production metadata. |
| Monitoring | `automation-logging`: ingestion, analytics, compliance/reliability signals, diagnosis, run and fleet views, evidence and program/ROI reports | **Keep.** Add private access, reliable ingestion identity, suitable query/retention behavior and freshness indicators. |
| Alerting | Jira, webhook/Teams, email, GitLab and GitHub-related operational issue workflows; deduplication and resolution | **Keep.** Add team-managed routing, connection tests, credential ownership and notification settings. |
| Cross-automation triggers | `automation_logging/triggers.py`, registry triggers and endpoint polling | **Extend.** Dependency/event triggering exists. A durable, user-managed pipeline execution model is a separate completion task. |
| Work queues | `activities/queue.py`: SQLite WAL, atomic claims, deduplication, retries, review, deadlines, dead-letter handling and exports | **Keep.** Explicitly local to one machine. Distributed team work allocation requires an additional shared queue service if included in launch scope. |
| Human approvals | `activities/approvals.py`: tasks, expiry, decisions, local UI/CLI and optional Windows group checks; dashboard reporting | **Keep and extend.** These are not missing wholesale. Remote team assignment, centrally authenticated decisions and permission enforcement remain. |
| Support and recovery | Doctor, remediation, debug bundles, notifications, logging spool and runbooks | **Keep and surface.** Make diagnostics and safe recovery available without requiring Python commands. |
| Migration | UiPath inventory/scaffold/parity tools and migration dashboards/playbooks | **Keep.** Useful adoption support; not a substitute for completing the main product lifecycle. |
| CI and release | Python/Node tests, Windows/Linux matrix, installer smoke/canary workflows, static checks, package/provenance/SBOM tools | **Keep and strengthen.** Add product journey, authorization, upgrade/recovery and real integration checks. Existing tests should remain part of release gating. |

## 2. Confirmed gaps and inconsistencies in this checkout

### A. No first-class team identity and adjustable application permissions

The current governance relies mainly on repository permissions, branch rules and PR/MR approvals. This is useful and should be retained for source/release governance, but it does not implement permissions within AutoStation for projects, automation execution, credentials, evidence, worker assignment or approvals.

Studio's server keeps `_sessions` in memory and describes itself as a single-user development tool. Its routes do not establish application users, workspace membership or resource authorization. It should not be repurposed as a shared team server without those changes.

**Needed:** authenticated users, workspaces, team membership, resource scopes, roles, custom permission combinations, service identities and a durable audit record. Enforce permissions in the service handling each operation, including downloads, searches, exports and worker requests.

### B. Authoring ends before a complete product-managed automation lifecycle

Studio can clarify a goal and scaffold a project. It does not provide the complete create/import → edit → configure → test → review → publish → operate lifecycle in one product.

Specific integration gaps:

- `automation_studio/scaffold.py` locates `tools/scaffold.py` by walking the repository structure. A separately installed Studio package does not carry that whole structure automatically.
- The contract contains `automation_yaml_additions`, but the scaffold endpoint passes only `project_yaml` to the bridge. Schedule and LLM/output additions therefore do not flow through that endpoint.
- The scaffolder validates project version and timeout, but its template values do not pass those fields through; the Python descriptor template hardcodes `0.1.0` and `1800`.
- The scaffolder advertises `node`, but this checkout has Python and transactional template trees, not an `automation-node` tree. The browser recorder offers another Node authoring path that needs a consistent integration.
- Verification is skipped by default through the Studio scaffold endpoint.
- Studio sessions do not survive restart, and its `--project` path is not actually used by the context-building calls in `server.py`.

**Needed:** finish these bridges before investing heavily in additional authoring UI. Save and reopen projects, preserve explicit settings, support existing automation imports, and distinguish a generated draft from a validated release.

### C. Fleet management is largely a generated snapshot with external action paths

`docs/SITE.md` describes the current UI as a static site with no server or database. `tools/site/site_ops.py` derives views from registry and telemetry. Run-now recipes link to workflows/commands; queue and approval views report state and direct decisions back to the requesting machine.

**Needed:** authorized application actions for creation, configuration changes, test/run, pause, schedule edits, publication, promotion, rollback and approval decisions. Commands need durable status, failure explanations and confirmation of worker receipt. A displayed button is not sufficient if the user still has to complete the action in a repository UI.

### D. Pipeline support is partial, not absent

Existing triggers connect automation outcomes and payload events to subsequent runs. That is useful orchestration infrastructure. It lacks a first-class pipeline definition/version, an end-to-end pipeline run record, explicit step dependencies and mappings, and a shared recoverable state machine for a pipeline's progress.

**Needed for the requested product:** create/edit pipeline definitions, select immutable automation versions, validate inputs and outputs, choose workers, represent waits/approvals and failure behavior, and show pipeline and step histories. Introduce branching and parallel execution only with defined retry, join, cancellation and recovery behavior.

`triggers.py` has a chain-depth limit of three. Document existing limitations and migrate trigger chains deliberately instead of silently reinterpreting them as unrestricted workflows.

### E. Team-grade access to telemetry and credentials needs redesign at the boundary

The root `SECURITY.md` explicitly documents public Pages dashboards and a credential embedded in the installer that can read and write the private logs repository. It also says telemetry can be forged. These are documented properties of the current distribution model, not hypothetical vulnerabilities invented for this review.

**Needed:** private operational access, individually enrolled worker identities, revocation and rotation, permission-scoped secrets, and trustworthy separation between telemetry and control commands. Retain endpoint DPAPI/Credential Manager support. Do not ship a shared fleet credential to every team in a generic installer.

Evaluate telemetry-triggered execution especially carefully: `automation_logging/triggers.py` can derive subsequent triggers from run records and emitted events. Team authorization and authenticated event origin must govern those transitions before this becomes a shared team orchestration feature.

### F. Release behavior conflicts with staged-rollout expectations

`.github/workflows/release.yml` invokes `tools/build_registry.py --auto-promote` and commits the regenerated manifest to `main`. The builder explicitly advances new releases to pilot and broad. In contrast, onboarding documentation describes a dev-only release followed by reviewed promotions.

**Needed:** enforce the intended production release policy in code and CI. New releases default to dev; pilot/broad require authorized promotion and auditable evidence. A development convenience flag must not bypass production policy.

The published installer workflow currently invokes the builder with `--allow-missing-secrets` and without requiring signing. Signing support already exists in the builder. Wire a distinct production path that enforces configured trust, required connections and the supported signing policy.

### G. “Unattended” and “standalone” require explicit supported meanings

Task XML uses `InteractiveToken`. The current model runs as the logged-in user; it does not provision or maintain an independent Windows desktop session. Browser/API automation and desktop UI automation have different session requirements.

**Needed:** state which job types require a signed-in/unlocked session; detect unavailable desktops and show an actionable blocked state. Define offline behavior, sleep/restart catch-up policy and disconnected-worker behavior. Do not promise that installing a desktop application supplies always-on shared scheduling or a remote Windows desktop.

The platform installer, automation dropper and bundled automation installer are valuable existing delivery options. The full product installer must additionally deliver the chosen authoring and management experience and its dependencies. The current platform builder stages runtime components rather than the full Studio/server product.

### H. macOS installation and native runtime integration are missing

The Windows installer is NSIS-based. `tools/build_framework_bundle.py` explicitly bundles Windows x64 Node, the install pages generate `.exe` links, the scheduler generates Windows tasks/scripts, and `secrets.py` uses DPAPI/Credential Manager. Off-Windows scheduler behavior includes dry-mode success rather than actual native scheduling. Its non-Windows secret fallback requires an explicitly insecure development setting. These paths cannot be shipped as macOS production support.

Much Python/Node logic is reusable, as the local tests demonstrate, but passing on macOS does not establish native installation, secure credential persistence or scheduling support.

**Keep shared business logic; introduce platform adapters for:**

- Installation layout, executable discovery and per-user data/config/log paths.
- Windows Task Scheduler and macOS launchd lifecycle integration, with the same product-level scheduling semantics and documented logged-in/session requirements.
- Windows Credential Manager/DPAPI and macOS Keychain, including enrollment, rotation, removal and recovery behavior. Never enable the development secret fallback to make Mac installation pass.
- Process-tree cancellation, locking, startup, tray/menu-bar notifications and uninstall cleanup.
- OS/architecture-specific Python/Node bundles and browser setup. Inventory native dependencies; select explicit Apple Silicon and Intel support based on supported runtime/dependency availability and test both if advertised.
- Browser executable/profile discovery, proxy/custom certificate support and authentication. Do not assume Windows Edge or Windows SSO exists on a Mac.
- Optional desktop capabilities. Windows UIA and Outlook COM remain Windows-specific. Browser, HTTP and portable file-processing automations can support both after verification; native desktop equivalence requires separate implementation.

**Installer interface and artifacts:**

1. Clicking Install opens an accessible dropdown with a Windows logo + “Windows” and Apple/macOS logo + “macOS”; logos supplement visible text. Support keyboard selection and screen readers.
2. Detect the visitor's platform only to suggest/preselect an option. Keep manual selection available for downloading on behalf of another machine. Resolve architecture explicitly or offer a verified universal artifact; never guess into an incompatible download.
3. Read downloads from release metadata keyed by product version, OS and architecture, including artifact URL, digest, signing identity/status, minimum OS, size and supported capabilities. Do not maintain scattered hardcoded links.
4. Keep the Windows NSIS path. Add a signed/notarized macOS application distribution, such as a `.dmg` containing the app with a supported per-user setup flow. Confirm the exact packaging choice through a clean-machine spike before committing to it. If an administrator-only package is needed for managed deployment, label that separately.
5. Bundle the complete supported application/runtime; neither installer should assume a developer already installed Python, Node, Git or package managers.
6. Show download/installation errors and prerequisites clearly. An absent, unsigned-for-production, unsupported or unverified artifact must not be presented as a working release.
7. Make automation compatibility explicit with supported platforms, architectures and required capabilities in the descriptor/registry. Validate this before assignment, publication and execution. A Windows-only automation can be managed from a Mac but must be dispatched to a Windows worker.

**Required OS-specific release gate:** build on the supported platform; verify package identity, signature and checksum; install under a normal user from the downloaded artifact; launch without developer tooling; create and run a portable automation; save/read credentials through the native store; register a real schedule and verify it fires; test restart/login, sleep/wake and permissions denied; upgrade while preserving projects/secrets; verify repair/uninstall. Test macOS privacy prompts and denial/regrant paths for any screen capture or accessibility features actually shipped. Exercise the published download through the dropdown in addition to testing a local build.

Use Windows and macOS CI for repeatable tests and installer checks, plus clean real/virtual desktop validation where hosted runners cannot reproduce OS trust, interactive permission or managed-device behavior. A skipped platform test must not count as verified support.

## 3. Minimum additions for an independently operable team product

### Product setup and shared state

Provide a supported setup flow for a team workspace, initial owner, storage location, worker enrollment, notification channels and optional LLM provider. Bundle and validate software dependencies; guide administrators through external identity credentials or certificates that cannot legitimately be supplied by the product.

Persist projects, members, permissions, automation drafts, immutable releases, schedules, pipeline definitions/runs, commands, approvals, connector references and audit events. Put this behind a versioned API. Preserve current manifest/package contracts for worker compatibility.

A team needs a shared authority to enforce permissions and coordinate shared work. Recommended direction: extend the existing Python application/service stack and retain the Windows execution agent. Allow the team service to be self-hosted with a supported installer/deployment recipe. GitHub/GitLab can remain optional source-control and CI integrations rather than mandatory everyday user interfaces.

Choose the actual storage/deployment configuration in a short technical design after validating concurrency and deployment constraints. Do not introduce a collection of distributed services merely to make the application appear enterprise-ready. Conversely, do not treat a shared SQLite file on OneDrive or a network share as a team coordination database.

### Adjustable permissions

Start with default roles whose permissions are configurable and resource-scoped:

| Default role | Intended permissions |
|---|---|
| Workspace owner | Manage membership, roles, workspace configuration and recovery ownership |
| Administrator | Manage allowed projects, workers, connectors and operational configuration |
| Builder | Create/edit drafts, configure allowed connections and run permitted tests |
| Release approver | Review and approve publication/promotion for assigned projects/environments |
| Operator | Run/pause/cancel/retry approved automations and manage authorized schedules |
| Reviewer | Decide assigned business approval tasks and view the minimum required evidence |
| Viewer | Read permitted catalog entries, runs and dashboards |

Implement permissions such as `automation.create`, `automation.edit`, `automation.run`, `release.publish`, `release.promote`, `schedule.manage`, `worker.manage`, `approval.decide`, `evidence.read`, `audit.read`, `secret.use` and `secret.manage`.

Scope them by workspace/project and environment, with per-automation restrictions where required. Separate secret usage from revealing its value. Prevent self-escalation and removal of the last recoverable owner. Permission revocation must affect subsequent requests and queued work according to an explicit policy.

Code execution deserves special treatment: authoring/publishing arbitrary code can grant access to the credentials and files available to its worker account. UI roles alone do not sandbox payloads. Keep workers and credentials separated between trust domains, and make this deployment rule explicit.

### Complete the automation lifecycle

Use existing scaffolding, recorder and SDK capabilities for three practical entry paths: create from a template, import an existing project, or record a browser task. AI assistance remains optional. Existing projects must remain maintainable without an LLM.

The product needs project persistence, editable metadata/parameters, connection selection, schedule configuration, version history, validation results, test execution, release review, promotion and rollback. Support code-based automations first; a universal drag-and-drop activity designer is additional scope, not a prerequisite for a useful initial product.

Make published releases immutable and retain the exact package digest, configuration revision and secret-reference identifiers used by every run. Keep secret values out of the release and logs.

### Complete pipelines and operational management

Build first-class pipeline definitions and run state on top of the current execution/trigger capabilities. Launch with a bounded set of behavior that can be tested: sequential steps, conditions, explicit input/output mappings, waits/approvals, timeouts and failure policy. Add parallel fan-out only when reliable claims, joins and recovery are implemented.

Dispatch must tolerate retries and disconnections. Use durable command IDs, acknowledgements, ownership/leases and reconciliation. Retries cannot guarantee exactly-once business effects: require idempotency keys or reconciliation for payments, emails, external record creation and other non-repeatable operations. Ambiguous results need a visible review state rather than automatic blind replay.

Integrate run history, live/recent status, evidence, pipeline-step detail, failed-item handling, alerts and approvals in the existing UI. Clearly show when data is stale. Treat pause-future-work, cancel-running-work and emergency-stop as distinct commands with defined semantics.

### Finish distribution and operation

Publish the full supported application/runtime combination with correct package resources, optional dependencies, version compatibility and uninstall behavior. Validate proxy/custom certificate environments, managed Edge restrictions, standard-user install, upgrades and offline recovery.

Supply retention settings, export and backup/restore procedures, supported schema migrations, rollback boundaries and a diagnostics UI based on the existing doctor/debug tools. A backup is only accepted once restoration has been demonstrated on another clean installation.

## 4. Completion plan, ordered to maximize reuse

| Stage | Work | Existing pieces reused | Exit criteria |
|---|---|---|---|
| 1. Baseline and reconcile | Establish supported OS/architecture/runtime versions; run suites and actual user journeys; resolve documentation drift; fix configuration-transfer gaps; prototype Mac packaging, native secrets and scheduling | Tests, CI, Studio, scaffolder, registry validation, Windows installers | Verified capability inventory; Mac feasibility demonstrated with real native integrations; production release rules agreed |
| 2. Team foundation | Persist workspace/project state; authentication; adjustable permissions; audit; connection/worker enrollment; shared API boundary | Studio/Python stack, registry validation/operations, trust and credential adapters | Two independent teams cannot read or modify each other's resources through UI, API, downloads, search or workers; restart preserves state |
| 3. Author-to-release journey | Integrate create/import/record, editing, parameter/connection setup, test runs, review, publication and staged promotion | Studio, recorder, templates, assist, package builder and registry operations | A new team builds and releases a working automation from a clean install without editing the platform repository |
| 4. Team operations and pipelines | Application commands; durable dispatch; pipeline definitions/runs; schedule ownership; remote approvals; recovery and optional shared queues | Runner, scheduler, triggers, approvals, queues, monitoring and alerting | Chained work recovers from worker/service restart; retries do not silently duplicate business effects; operators can diagnose and resolve failures |
| 5. Release qualification | Full-product Windows and macOS packaging, OS dropdown, upgrades, trust/rotation, backup restore, supported external integrations, independent pilot and support documentation | NSIS builders, canary, smoke tools, doctor, debug bundles, runbooks; new Mac adapters/distribution | Independent team passes the acceptance exercise below on both advertised platforms; actual published installers pass native OS checks; release is reproducible and recovery is demonstrated |

Do not attach calendar estimates before stages 1–2 establish the chosen deployment and pipeline scope. Separate missing implementation, integration effort and external validation in the backlog; each item needs an owner, dependency and measurable acceptance result.

## 5. Release acceptance exercise

Use a clean supported environment and a team that did not develop AutoStation:

1. Select each operating system through the logo dropdown, download the published artifact, install the complete product and create a workspace on clean Windows and macOS systems using the documented setup flow. Verify the advertised CPU architectures and minimum OS versions.
2. Add users with builder, operator, reviewer and viewer permissions; prove denied operations fail through direct API calls as well as the UI.
3. Create one API/file automation and one browser automation using the supported creation/recording paths; import an existing project.
4. Set real parameters and secret-backed connections; restart the application; verify all configuration survives without secrets appearing in exports or logs.
5. Run tests, publish a dev version, approve pilot promotion and then broad promotion; prove ordinary edits cannot jump directly into broad.
6. Schedule work and run a pipeline with a dependency, conditional failure and human approval; inspect item outcomes and evidence.
7. Disconnect a worker, restart the service mid-run, crash a worker after an external side effect, and interrupt an upload. Reconcile outcomes without silently losing work or creating duplicates.
8. Pause new work, cancel running work where supported, roll back a release and revoke a user and worker identity. Confirm each action has the promised effect and audit record.
9. Rotate a connection credential and a registry trust key without exposing them or requiring an undocumented reinstall procedure.
10. Upgrade a populated installation; preserve old run history and pinned releases. Back up and restore to a clean instance. Verify permissions, secrets recovery procedures and artifact references.
11. Uninstall an automation while retaining shared components used by another one; remove the product according to its documented data-retention choice.
12. Have the independent team diagnose an induced failure using only the product and supplied support materials.

## 6. Explicit scope decisions and work to defer

- macOS and Windows are required product installation targets. Windows is the currently implemented execution target; Mac native integration is launch work. A cross-platform management interface does not make platform-specific desktop automations portable.
- Shared queues are required if teams need distributed processing or worker failover. Retain local queues for local jobs; do not misrepresent them as distributed.
- Desktop-session provisioning, Citrix vision, SAP GUI/mainframe/Java-specific adapters and process mining are separate capabilities. The repository already documents several as gaps; add them only for a committed launch use case.
- Keep Git-native governance available. Remove mandatory dependence on a particular personal repository, not the useful ability to integrate with source control.
- Keep the existing UI, runtime and components wherever their contracts fit. Change boundaries and missing behavior deliberately; a frontend rewrite or a large microservice architecture is not implied by this review.
- Review redistribution rights, dependency licenses, support ownership and signing/publisher identity before distributing the bundled application outside its current team. The framework package is currently marked private and UNLICENSED; a product distribution policy must be explicit.

## 7. Validation notes

The review includes source inspection across component implementations, tests, workflows, templates and product documentation. Local tests supplement that assessment but do not demonstrate real Windows installation, a managed browser session, an internal LLM connection or functioning private infrastructure.

Local validation: the Python suites passed after removing inherited Git configuration for one logging-suite rerun: **1,786 passed, 30 skipped** across the Python components/tools/examples. Both Node suites passed (the certification automation had one platform-specific skip). The offline end-to-end demo passed packaging/reproducibility, registry operations, simulated machine installation/execution, retry, pause/resume, log ingestion, analytics, diagnosis, dashboards and notifier output. These are source/test results, not proof that an installer works on macOS or Windows.

The Python test environment used for this review is macOS with Python 3.15, outside the repository's primary CI matrix. Temporary dependencies and a test copy were created under `/private/tmp`; the OneDrive repository was not modified for this review. Windows installer and real desktop/browser/infrastructure verification remain outstanding; no macOS installer exists in the reviewed delivery paths.

The central recommendation is to complete and connect the existing platform: team identity and authorization, persistent projects, a fully integrated author-to-release journey, durable shared operations, and a qualified full-product distribution.
