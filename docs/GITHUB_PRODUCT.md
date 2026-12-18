# AutoStation in the existing GitHub application

The existing Pages site, four-tab theme, registry, Releases and Actions remain the
product. There is no replacement team database, login system or second fleet UI.
GitLab remains supported through the existing provider adapter and CI templates.

## Register, configure and release automations

Open Fleet → Admin actions → **Create, configure, and chain automations**. Choose
Register an automation, enter an owner and description, and prepare the reviewed
request. The page generates inputs for the existing ops-action workflow and an
authenticated GitHub CLI command. It never asks for a provider token.

Registration creates a paused entry with no released versions. Edit metadata or
schedule through the same form. Version/ring changes still use the existing
publish, promote and rollback operations, with their normal PR/MR approval gates.
A form submission is a request, not a deployed configuration change. Inspect and
approve the actual generated manifest diff in GitHub before release.

To create source, use the local authoring companion from the desktop install or
run `python tools/amx.py studio` from a configured source checkout. The companion
serves the existing Pages shell when AUTOSTATION_SITE_DIR is set; `/studio` keeps
the existing design wizard available. Deterministic project templates work
without an LLM. Sessions, clarifications and design results persist locally.
The companion accepts loopback requests only and writes projects beneath the
current user's home directory; it is not a shared authenticated server.

The same authoring section can import a bounded Python/Node source ZIP, edit
registered existing files with optimistic content digests, and export a repeatable
source ZIP. Projects stay beneath `~/autostation-projects`; no import executes code
or installs dependencies. ZIPs need automation.yaml at their root; limits are 100
files, 250 KB/file, 750 KB expanded and 700 KB compressed, using ASCII
paths. Traversal, symlinks/case collisions, known secret material and dependency
install hooks are refused. Text assets and validated passive PNG assets are preserved. Exact pinned
dependency declarations are metadata only; arbitrary binaries and automatic
dependency installation remain unsupported. A reviewed SHA-256 can bind a team
ZIP import to its immutable handoff. The same panel starts bounded recorder
capture, edits the converted draft and explicitly runs/tests its exact digest.
Tests execute trusted source as your OS account, not in an OS sandbox; review
source before running. See [local authoring](LOCAL_CONNECTIONS.md). Review contents before sharing,
then use the normal GitHub source PR and release flow. See the Studio README for
API and export boundaries.

Generated projects include GitHub Actions for Windows/macOS validation plus the
existing GitLab template. PR jobs have read-only repository permissions and no
deployment secrets. Main jobs upload a package artifact without publishing it.
Set protected `AUTOSTATION_PLATFORM_REPOSITORY` and `AUTOSTATION_PLATFORM_REF`
variables to the reviewed platform location/ref (prefer a reviewed SHA). Keep
platform tools in their separate checkout so they are not packaged as payload.

For the current main delivery pipeline, add the completed project under
`components/automations/<name>` in AutoStation and submit a normal source PR.
Complete ownership/catalog metadata, bump its version, and exercise its target
systems. After merge, immutable packages enter dev. Pilot/broad use reviewed
promotion, not automatic promotion from main. Separate-repository CI artifacts
are not automatically registered or deployed.

## Named event-chain pipelines

Use the same Admin actions composer to save a named pipeline. Definitions live in
manifest.yaml and changes open PRs. New definitions default disabled. Example:

```yaml
pipelines:
  finance-nightly:
    model: event-chain
    enabled: false
    description: Collect invoices and then route them
    owner: finance@example.com
    steps:
      - automation: automation-invoice-collect
        ring: dev
        slot: poll
        params: {period: yesterday}
        on_status: success
      - automation: automation-invoice-route
        ring: dev
        slot: poll
        params: {}
        on_status: success
```

Each of 2–4 distinct automations must be released in the same selected ring and
have the named poll slot. A step's on_status selects its outcome required before
the following step starts; params are bounded literal scalars. Enable the reviewed
definition and choose Run a named pipeline to queue its first step through the
protected triggers branch. Ordinary unrelated runs do not start a named chain.

Following steps retain pipeline/run/step provenance, ring and exact definition
digest bound to the selected release versions/checksums. Promotion, rollback,
disabling, deleting or editing a definition prevents old lineage from
advancing; deliberately start another run after reviewing the change. Existing
polling, logging and publication latency applies. These are event chains over the
existing trigger model: they do not provide a durable distributed transaction
engine, arbitrary loops, parallel joins, output expressions or exactly-once
external business effects. Authenticated pipelines also support bounded result
conditions, public scalar mappings and provider-reviewed approval/rejection gates,
with durable checkpoints on the existing triggers branch. These features require
explicit device enrollment and authenticated runs. Legacy records remain advisory.
See [pipeline contracts](PIPELINES.md) for fields and restrictions; verify business
effects in the target system before retrying uncertain work.

## Adjustable Git-native permissions

Repository membership, private-site access, protected branches and CODEOWNERS
remain authoritative. An optional reviewed operator_access policy further limits
which provider identities can request specific operations and target names:

```yaml
operator_access:
  enforced: true
  roles:
    finance-builders:
      members: [github:alice]
      actions: [new-automation, edit-automation, upsert-pipeline, pipeline-use]
      targets: [automation-finance-*, finance-*]
    finance-operators:
      members: [github:bob]
      actions: [pause, resume, pipeline-run, trigger-add]
      targets: [automation-finance-*, finance-*]
```

Pipeline creation also checks pipeline-use for every referenced automation;
execution checks trigger-add for each referenced automation. Permission to name a
pipeline does not grant execution on arbitrary other-team automations. Identities
come from the trusted GitHub/GitLab CI context, never a browser parameter. Missing
policy preserves existing behavior. Protect policy/workflow/source changes with
review rules: the policy cannot constrain someone who can bypass those rules and
change the enforcing code. Use provider settings to invite/remove people; the
static site is not an independent identity system.

## Windows and macOS distribution

Signing setup can wait while development continues. See
[development releases and current-user authentication](DEVELOPMENT_RELEASE.md)
for the internal candidate path and its boundaries.


Install automation dropdowns offer Windows and macOS with their platform icons.
Actual choices come from reviewed per-automation installer metadata, including
OS, architecture, released payload version, SHA-256, signing and qualification
evidence. Mac options remain unavailable until a matching signed and verified
installer is published. The legacy Windows download remains available as its
existing development path; it does not establish production qualification.

Native framework variants are separately hash-verified by OS/architecture; a Mac
must not download a Windows Node runtime. Windows-native UIA/Outlook operations
remain platform-specific. A cross-platform package must be tested with the
actual automation on every advertised OS, not merely compiled there.

Installer production signing/notarization, managed-device permissions, real
browser/SSO behavior, non-admin installation, upgrade and clean uninstall require
the documented native qualification exercise. Generated build metadata starts
unverified. Record real qualification evidence before enabling a public download.
This source change supplies the implementation and testable build paths; it is
not evidence that a particular published binary passed those external checks.

## Operations and remaining boundaries

Keep existing fleet monitoring, evidence, diagnosis, alerts, pause/resume and
rollback workflows. Registry manifests and approved source remain the source of
truth; local authoring projects are drafts until released through that flow.
Public Pages and shared logging credentials retain the data-access limits in
SECURITY.md and LIVE_LOGGING.md. Use the existing private deployment/access
configuration for team data; do not assume an operator policy makes public Pages
private. Native credential adapters replace development fallbacks for real local
secrets. Sensitive values do not belong in metadata, workflow inputs or pipeline
params. Existing runbooks remain the recovery and support reference.

For native-vault references, parameter defaults and source handoff, see
[local connections](LOCAL_CONNECTIONS.md). Payloads opt into the tested Python/Node
settings helper; arbitrary existing code is not silently rewritten.

## Team setup, stopping work and recovery

Use `python tools/amx.py deployment-plan init --help` to prepare the existing
provider configuration locally. It validates desired settings and emits reviewable
fragments; actual membership, protections and Pages visibility still need provider
verification. See [onboarding](DEPLOYMENT_ONBOARDING.md).

Pause retains its future-run semantics. [Exact-run cancellation](CANCELLATION.md)
adds local control and a reviewed `cancel-run` manifest operation; remote delivery
uses existing signed registry publication and is subject to its latency.

[Recovery checkpoints](BACKUP_RESTORE.md) preserve supported control/design state
and optional quarantined local business state. Restoring never installs schedules,
executes packages or silently replays uncertain queue work. The source-to-runtime
contracts are mapped in [integration](INTEGRATION_MAP.md).

After upgrading the platform to this release-bound pipeline format, start new named
pipeline runs. Previously queued definition-only fingerprints intentionally no
longer match; they must not silently continue under different payload releases.

## Enroll and observe privately

Public installers contain no shared upload credential. Enroll the installing
user’s approved repository access and device signing identity explicitly through
the installed wrapper. Device proposals contain only public-key/scope metadata
and require reviewed provider operations. See [logging enrollment](LOGGING_ENROLLMENT.md)
and [device identity](TELEMETRY_IDENTITY.md).

Public Pages publishes safe aggregate counts according to publication policy.
For detailed views in the same shell, use `python tools/amx.py private-fleet sync
--logs-repository TEAM/PRIVATE-LOGS`, followed by `python tools/amx.py private-fleet
serve`. The helper uses the current user’s GitHub CLI login and loopback companion.
See [publication privacy](PUBLICATION_PRIVACY.md).
