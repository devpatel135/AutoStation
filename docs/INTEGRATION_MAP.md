# Existing product integration map

The authoritative delivery path remains source PR → existing Actions → immutable
registry package → reviewed manifest/ring assignment → Pages registry → endpoint.
The existing GitLab component pipelines consume the same contracts. No additional
hosted API, tenant database or replacement site is deployed by these changes.

| User task | Existing integration | Added behavior |
|---|---|---|
| Team setup | Provider settings, setup_live.py, harden_repo.py, portal config and registry policy | deployment_plan.py prepares/validates desired configuration offline; owners apply provider settings |
| Author source | Local Studio in the current Pages Fleet authoring panel | Persistent sessions, bounded import/edit/export with passive PNGs, recorder-to-test jobs, pinned dependency declarations, local connections and immutable team handoff |
| Publish/promote | release.yml, registry ops, ops-action.yml, protected PRs/MRs | New packages enter dev; existing promotion/rollback controls remain authoritative |
| Install | Existing Install tab, per-automation catalog, installer-dev.yml, Releases | OS picker and native per-automation builders; unsigned candidates remain distinct from qualified downloads |
| Schedule/run | Wrapper lifecycle, native Task Scheduler/launchd, signed registry/triggers | Native artifact selection; release-bound event chains, authenticated conditions/public mapping, durable Git checkpoints and reviewed gates; no second scheduler authority |
| Stop work | Future-run pause and reviewed registry changes | Exact-run local cancellation and signed-registry cancel-run requests, separate from pause |
| Observe | Ingestion, analytics, fleet views, issues, diagnostics and notifications | Enrolled device signatures and replay receipts; per-user upload credentials; public aggregate/private local details; cancelled/advisory records cannot satisfy authenticated gates |
| Recover | Reinstall/self-heal/trust checks | Local checkpoints and offline restore; native credential re-enrollment stays explicit |
| Qualify | Existing CI, installer smoke and canary workflows | Mac CI entry, Pages JavaScript checks, optional native exercises and artifact-bound evidence |

Registry operations use `registry.ops.ACTION_PARAMS` and `policy.authorize` before
CI mutates state. Workflow inputs, Admin requests, schema and runtime reading must
agree. Authentication stays with GitHub/GitLab; no provider token goes into browser
source or generated commands. Protection rules are required even with role policy.

Descriptors and immutable version records describe supported OSes and requirements.
The wrapper refuses incompatible native artifacts. Installing another automation
must not delete shared Windows components or another Mac app's profile. Mac vault
namespaces include the runtime profile: source-time enrollment does not silently
provision a different installed profile.

Static Pages is a generated snapshot. Workflow completion, publication and endpoint
polling introduce latency. A prepared request is not a deployed change; a trigger
is not worker receipt; telemetry is not proof of a business transaction.

Run `python tools/test_all.py`: component suites use separate processes to prevent
import/fixture leakage. Existing CI covers Windows/Linux Python3.9/3.12 plus a Mac
Python3.12 entry. Node syntax checks cover components and Pages tools. Native tests
mock scheduler/vault boundaries unless an explicit disposable-host exercise runs.

`python tools/e2e_demo.py --out /PRIVATE/TEMP/e2e` exercises package, registry,
endpoint, retry/pause, ingest and dashboard behavior offline. Its VDI simulation is
not native installer qualification. Build with `python tools/build_site.py --out
/PRIVATE/TEMP/site`, then `python tools/check_site.py /PRIVATE/TEMP/site`. Real
deployments use published immutable artifacts rather than source placeholders.

See [development releases](DEVELOPMENT_RELEASE.md), [onboarding](DEPLOYMENT_ONBOARDING.md),
[recovery](BACKUP_RESTORE.md) and [qualification](QUALIFICATION.md). Actual provider
settings, native credentials, integrations and clean-machine acceptance need real
observations; source checks cannot substitute for those observations.

The existing release workflow also prepares a native ARM64 framework archive and
merges its immutable ZIP/sidecar into the same registry-artifacts branch. Pages
regeneration reuses historical native variants, so a Mac installer and subsequent
registry updates share one source/version authority. Intel Mac variants are not
advertised by this job; real runner execution remains a release verification step.

See also [device identity](TELEMETRY_IDENTITY.md), [logging enrollment](LOGGING_ENROLLMENT.md),
[private views](PUBLICATION_PRIVACY.md) and [pipeline gates](PIPELINES.md).
