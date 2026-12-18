# Shipping traceability and remaining qualification

The product direction is the existing GitHub Pages application, its current theme,
registry and reviewed GitHub/GitLab workflows. Per-automation installers target
Windows and macOS. No separate hosted control plane, tenant database or replacement
identity system is part of this change. See [product usage](GITHUB_PRODUCT.md).

This status maps the original repository review and acceptance exercise to actual
implementation. Source implementation and passing automated tests do not establish
that a published binary, enterprise integration or target automation was qualified.
Final suite counts belong in the change's validation report; this document describes
what those tests establish and what remains for owners to prove.

## Current delivery scope

The implementation target remains the existing Git-native product, with integrated
local authoring/runtime tools and unsigned development candidates. Publisher
signing identities are deferred. See [development releases](DEVELOPMENT_RELEASE.md)
for dev builds and current-user authentication, and [qualification](QUALIFICATION.md)
for optional evidence recording and later production gates. Native exercise scripts
are in `tools/qualification/`; they default to preflight and preserve unperformed
checks. These additions do not turn the outstanding real-world acceptance items
below into completed results. The user will push the local branch manually.

## Capability and completion matrix

| Original requirement | Existing implementation retained / work added | Evidence and remaining work |
|---|---|---|
| Keep existing runtime and activity library | Existing run lifecycle, retries, item logging, SDK, browser recorder, diagnostics, queues and approvals remain | Existing Python/Node suites and offline lifecycle tests remain regression gates. Real target-system behavior still needs pilot evidence. |
| Standalone team use | Existing Pages interface and GitOps delivery remain authoritative; optional local Studio companion handles source generation | This remains an engineering-operated Git-native product. Bounded local source import/edit/export now exists in the same authoring panel; guided offline deployment planning now validates the existing provider configuration. Actual provisioning and reviewed release approvals remain in GitHub/GitLab. |
| Users and adjustable permissions | GitHub/GitLab accounts and repository teams; protected PR/MR approval; optional operator_access role/action/target policy | CI tests exercise denial, mutation ordering and pipeline-reference scopes. Provider configuration must be applied and reviewed by repository owners. This is not independent application identity, SSO provisioning or hard tenant isolation. |
| Create and import automations | Existing scaffolders/recorder retained; Node template added; version/timeout preserved; local contract settings transferred | Template/lifecycle and safe ZIP import/edit/export tests preserve text and validated passive PNG assets, reject unsafe archives/stale writes, and retain exact pinned dependency declarations without installing them. Bounded recorder capture converts into editable source with private inputs omitted; explicit digest-bound test/dry-run uses the existing runtime test harness. Generic binaries, dependency installation and a universal visual designer remain unsupported. |
| Persist authoring | Local Studio sessions, context snapshots, clarifications and results stored in SQLite | Restart/delete tests; same-origin/loopback boundary tests. Shared simultaneous editing, server-side project libraries and team draft synchronization remain outside this static architecture. |
| Existing UI management | Current Fleet/Admin panel gains reviewed create/edit requests and pipeline management; no new theme | Generated site, escaping, workflow parity and provider integration tests. GitHub/GitLab remain the place to authenticate, inspect and approve changes. |
| Schedules and metadata | Reviewed allowlisted automation edits, validation, real timezone checks; existing endpoint scheduler retained with native platform integration | Invalid edit tests preserve the original manifest. Sleep, DST/session availability and managed-device behavior need native qualification. |
| Pipelines | Named 2–4 step same-ring event chains retain poll slots and release-bound lineage; authenticated completions support safe result-path conditions, bounded public output mapping and provider-reviewed human gates; bounded run checkpoints persist on the existing protected triggers branch | Tests cover conditions, mapping failures, exact approval identity/run/digest, restart deduplication, revoked devices and concurrent checkpoint writes. GitHub non-force commit and GitLab last-commit comparison fail closed on conflicts. Promotion or rollback invalidates old lineage. No arbitrary DAG, loops, parallel joins, distributed transaction database or rollback of external effects is provided. See PIPELINES.md for bounded retention and public-mapping restrictions. |
| Release governance | Existing immutable packages and promotion/rollback operations retained; default main delivery targets dev | Release-policy CLI/workflow tests. Existing broad/pilot assignments and provider branch protections require owner review before a real rollout. |
| Monitoring and diagnostics | Existing run/evidence dashboards, fleet status, alerts, diagnosis, doctor and debug bundles retained | Public Pages emits only policy-selected aggregate counts/freshness; detailed views use the same local shell after current-user provider download. CI refuses detailed local-preview publication; operational issues require a verified private destination. Both provider templates avoid detailed public dashboards. Actual provider access, freshness/latency and retention require deployment validation. |
| Shared telemetry trust | Explicit native-vault device enrollment, reviewed public-key/scope registration and revocation; signed run/heartbeat/lifecycle/evidence records; persistent hash-only replay receipts and authenticated pipeline verification | Public installer CI embeds no shared logging token. Each user explicitly enrolls native-vault or current-user GitHub CLI upload credentials; repository access remains provider-controlled. Legacy/advisory records cannot satisfy authenticated pipeline gates. Signatures prove enrolled origin and scope, never business effects. Previously distributed shared tokens must be revoked remotely. This is not a write-only ingestion service: endpoint repository writers may read logs allowed by provider ACLs. |
| Queues and approvals | Existing local durable queues and local approver/UI/CLI retained; optional recovery restores business state into quarantine | Populated SDK recovery tests preserve pending items and route uncertain claims to manual review. Distributed worker queue fan-out, remote identity-backed business approvals and cross-machine transaction leasing remain unimplemented. |
| Native credentials | Windows security integrations retained; macOS adapter plus local project connection UI and reference-only Python/Node settings consumers added | Unit/adapter tests do not prove real Keychain prompts, enterprise policy, rotation or vault recovery; exercise under the installing account. Never enable insecure development fallbacks for production. |
| OS-specific runtime artifacts | Registry platform_artifacts records keyed by OS/architecture; checksum, URL and path checks; native framework selection | Metadata/selection tests include wrong OS, unsafe paths, hashes and legacy compatibility. The existing release job now builds/merges native ARM64 framework ZIPs into the same immutable artifact branch; Pages retains them. Actual workflow execution and architecture qualification remain required; this job does not advertise Intel Mac output. |
| Windows/macOS install menus | Existing install cards gain OS labels/icons and qualified per-automation release metadata | Generated final-shell/menu tests. Unavailable or unqualified Mac artifacts stay disabled; a UI option is not an installer qualification result. |
| Installer distribution | Existing Windows installer retained; Mac application/installer build and signing/qualification paths supplied | Build plans and scripted native smoke checks. Production certificates, signing/notarization, real downloaded install/upgrade/uninstall and managed-machine verification remain owner actions. |
| Dependencies and supply chain | Existing pinned actions, provenance/SBOM tools retained; generated GitHub workflows use separate platform checkout | PR jobs have no deployment secrets and upload no release. Owners must set/review protected platform repository/ref variables and bundled-software redistribution rights. |
| Backup, restore and upgrades | amx backup/restore checkpoints preserve control state, replay floors, consumed triggers, optional Studio designs and quarantined built-in queue/approval records | Tests exercise consistent snapshots, populated recovery, uncertain work quarantine, atomic rollback and stronger replay floors. Native credentials require deliberate re-enrollment; actual machine upgrade/restore qualification remains. |
| Migration and support | Existing UiPath inventory/parity tools, examples, support channels and runbooks retained | Regression tests retained. Independent teams still need a documented pilot and a named owner/support model before broad release. |

## Original acceptance exercise

| Acceptance item | Current status | What completes it |
|---|---|---|
| 1. Clean install and workspace setup on both OSes | Build/menu implementation and automation metadata checks; no new shared workspace service | Owner publishes actual signed/native-qualified per-automation installers; independent users install on clean supported OS/CPU combinations and connect to the existing registry. |
| 2. Role and permission denial through direct operations | Provider-scoped operator policies and direct CI operation tests implemented | Apply branch/Pages/team settings in the real provider and test approved/denied users, including revoked identities and pipeline reference targets. |
| 3. Create API/file and browser automation; import existing code | Recorder → editable draft → explicit test/dry-run → reviewed source handoff implemented in the existing authoring panel | Bounded Python/Node ZIP import, passive PNG assets, pinned dependency declarations, immutable team ZIP handoff and deterministic export are implemented/tested locally. Recorder/test subprocesses have bounded duration, cancellation and private output cleanup. Source tests execute as the current OS user, not an OS sandbox. Independent teams must exercise actual target/browser behavior and review source PRs; arbitrary binaries and automatic dependency installation remain unsupported. |
| 4. Persist parameters/connections across restart without leakage | Local design persistence and native credential paths; bounded metadata and rendering checks | Real native-vault tests, connector setup and data-classification review. Local project connection UI stores native-vault references; parameters and references persist/export through supported SDK consumers. Source enrollment does not provision a different installed profile. A centrally managed team vault is outside this deployment model. |
| 5. Dev/pilot/broad release and enforcement | Existing release controls plus dev-only main delivery regression coverage | Configure real provider approvals and demonstrate staged deployment/rollback on pilot machines. Legacy unsigned development installer publication is not production approval. |
| 6. Pipeline dependency, condition/failure and human approval | Authenticated event chains now support result-path conditions, public scalar mapping, durable checkpoints and exact provider-reviewed approval/rejection gates | Automated tests cover supported condition/failure, waiting/restart, approval denial, revocation and duplicate/conflicting checkpoint paths. Demonstrate the actual provider PR/MR → checkpoint → publication → native endpoint round trip. Approval is a reviewed Git-native pipeline decision, distinct from distributed business-approval infrastructure. |
| 7. Worker/server restart, disconnection and uncertain external effects | Existing endpoint recovery/spooling and bounded chain deduplication retained | Inject failures on native pilot machines; verify target effects before retry. Exactly-once external effects and distributed transactional recovery remain open. |
| 8. Pause, cancellation, rollback and identity revocation | Existing future-run pause/rollback and provider-role restrictions retained | Demonstrate provider revocation and pause propagation. Exact-run local cancellation and reviewed signed-registry cancel-run operations are implemented; cancellation cannot undo external effects and publication/polling is not an instantaneous emergency-stop channel. |
| 9. Rotate credentials and registry trust keys | Existing trust rotation retained; per-user logging credential rotation/cleanup and device enroll/revoke operations added | Owner performs actual overlapping credential/key rotation, revocation and recovery on both OSes. |
| 10. Upgrade and restore populated installation | Existing installer/self-heal and compatibility foundations retained | Control/design checkpoints and optional quarantined queue/approval recovery are implemented/tested. Actual native upgrades, supported rollback, operator reconciliation and vault re-enrollment must still be exercised. |
| 11. Uninstall one automation without harming another | Existing shared-component uninstall behavior retained; native installers extended | Run downloaded installer/uninstaller on each OS and verify schedules, shared runtime, local state and deliberate credential/data retention. |
| 12. Independent team diagnoses an induced failure | Existing doctor/evidence/alerts/runbooks retained | A team that did not build AutoStation completes onboarding and incident exercise without developer assistance. |

## Integration and supported boundaries

See [integration map](INTEGRATION_MAP.md), [onboarding](DEPLOYMENT_ONBOARDING.md),
[local recovery](BACKUP_RESTORE.md), and [cancellation](CANCELLATION.md). New tools
use the existing amx dispatcher, registry operations, provider policy, Pages theme
and native runtime contracts. CI now includes a native Mac regression entry and
syntax checking for Pages JavaScript as well as component JavaScript.

The historical shared-service proposal is superseded. Arbitrary DAG execution,
parallel distributed queues, central business-approval identities, multi-tenant
isolation and a universal visual designer are not features of this static/Git-native
release. Local approvals/queues, reviewed provider releases and bounded sequential
event chains with provider-reviewed gates remain supported. They must not be marketed as those larger systems.
Exactly-once external effects require target-system idempotency/reconciliation;
no client runtime can infer them merely from a successful log upload.

## Owner release actions

1. Configure repository/team access, Pages visibility, protected branches,
   CODEOWNERS and enforced operator policies in the actual GitHub/GitLab projects.
   Review public registry/control metadata and any output mapped into public
   triggers. Keep log repositories and detailed issue destinations private;
   restrict GitLab CI artifact/job-token access and use protected replay caches.
   Enroll users and devices explicitly, verify denied/revoked identities, and
   revoke shared upload tokens from previously distributed installers.
2. Configure signing identities and protected CI variables. Build immutable native
   runtimes and per-automation installers; preserve checksums and build evidence.
3. On each advertised OS/architecture, download through the final install menu and
   verify signature/trust, install as the supported user, run the actual payload,
   restart/login, exercise schedules and OS prompts, upgrade and uninstall. Keep
   the resulting qualification evidence with the release.
4. Publish reviewed installer metadata only for artifacts that passed those checks.
   Enable Mac download links only with the matching signed, verified artifact and
   evidence. Do not relabel a generated build as verified.
5. Validate real browser/SSO, proxy/certificate, LLM and notification integrations,
   retention/private-data settings and recovery runbooks. Complete an independent
   pilot before broad promotion.

The repository now contains additional product functionality and regression tests.
The open items above remain part of the shipping assessment; they must not be
removed from the backlog or described as complete because the site builds.

## Development completed in this local revision

The former source gaps for authenticated telemetry, private detailed fleet access,
bounded conditions/mapping, durable Git checkpoints, reviewed pipeline gates and
recorder-to-test authoring are implemented. See [validation](VALIDATION.md),
[pipeline contracts](PIPELINES.md), [publication privacy](PUBLICATION_PRIVACY.md),
[logging enrollment](LOGGING_ENROLLMENT.md) and [device identity](TELEMETRY_IDENTITY.md).

Items requiring actual provider configuration, real credentials, independent
users or unavailable Windows/clean machines remain **unperformed qualification**,
not missing implementations silently marked complete. Publisher signing is
explicitly deferred. The larger distributed/shared-service capabilities listed
above remain outside the agreed Git-native product scope.
