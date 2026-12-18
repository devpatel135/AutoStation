# Onboard another team using the existing Git-native product

AutoStation already has GitHub/GitLab account permissions, operator role policy,
reviewed registry operations, Pages, installers and release workflows. The offline
planner below connects those existing pieces; it does not introduce another service,
identity database, UI theme or deployment pipeline.

## Prepare a local configuration

The planner accepts public configuration and **secret names only**. It never reads
a provider login, asks for tokens, contacts a provider, invokes `setup_live.py`,
changes provider settings, dispatches a workflow or changes your manifest.

Keep the working config/report outside tracked source if repository names, owners
or role membership are internal information. Do not paste credentials into them.
For example, use a private directory you already created:

```bash
python tools/deployment_plan.py init --provider github \
  --repository YOUR-ORG/AutoStation --owner @YOUR-ORG/platform-approvers \
  --guided --out /PRIVATE/LOCAL/DIRECTORY/deployment.json
python tools/deployment_plan.py check \
  --config /PRIVATE/LOCAL/DIRECTORY/deployment.json \
  --report /PRIVATE/LOCAL/DIRECTORY/deployment-report.json
```

`init` creates a new file and refuses to overwrite existing work. `--guided` asks
only for the responsible owner/team and initial operator username (plus organization
GitLab URL when applicable), never authentication secrets. Without `--guided`, edit
the deliberately incomplete role policy before checking. Files are written with
owner-only permissions where the OS supports them.

A valid internal configuration does **not** need a publisher signing certificate or
registry signing seed. Production distribution has additional planned requirements;
those do not block unsigned development candidates or source readiness.

## What the local check establishes

The report finds missing or invalid settings for:

- Provider/repository identity and the actual default branch.
- Accountable owner/team handles and existing `operator_access` members/actions/targets.
- Desired source of provider authentication; role members must match the chosen provider.
- Pages visibility, live telemetry and distinct private log storage.
- Protected default, registry-artifacts and triggers branches.
- Independent code-owner review and protected production environments.
- Read-only default workflow permissions, with write grants confined to explicit jobs.
- CI variable/secret **names**, without accepting their values.

Public Pages supports `telemetry_publication: aggregate` or `none`. The planner
emits the corresponding `publication.policy.json` fragment. Detailed operational
telemetry is rejected for public publication; making the input logs repository
private does not make generated dashboards private. Use the existing local private
companion with the current user’s provider access for detailed views. A configured
private Pages checkbox does not change the publisher’s aggregate boundary. See
[publication privacy](PUBLICATION_PRIVACY.md).

The policy validator is the existing registry policy implementation, not a second
permissions model. The report emits reviewable fragments for `portal.config.json`,
`manifest.yaml` operator policy, and CODEOWNERS. The CODEOWNERS fragment is a
conservative all-files owner rule: review its ordering against existing more-specific
rules before changing the actual file. It does not grant provider membership or
write permission on its own.

`local_configuration_valid: true` means desired configuration is internally
consistent. Every report still says `provider_verified: false`,
`remote_changes_performed: false` and `deployment_ready: false`. The planner cannot
prove remote settings by reading a local checkbox, and it never accepts an
`applied: true` override.

## Owner deployment checks remain explicit

A repository/project owner reviews and applies the intended changes through the
existing provider settings and reviewed source changes. The report links the
appropriate provider pages. Independently verify:

1. Intended owners and operators have the expected project access; outsiders and
   revoked users are denied. Replace original developer ownership deliberately.
2. Actual Pages access matches the privacy plan, including an unauthenticated check
   and the installed runtime's registry read path. Provider support varies by plan.
3. Default/artifact/trigger branch rules prohibit destructive changes, enforce real
   independent review and have no inappropriate bypasses.
4. Production jobs and secrets are restricted to reviewed default-branch code.
5. Private logging permissions and actual delivery work. Public installer builds
   contain no shared upload token. Enroll each installing user’s logging access and
   each device’s native-vault signing identity explicitly, then review the public
   device proposal through provider policy. Revoke any previously distributed
   shared logging credentials. See [logging enrollment](LOGGING_ENROLLMENT.md) and
   [device identity](TELEMETRY_IDENTITY.md).
6. GitHub Actions may create reviewed PRs using the configured bot identity. When
   default `GITHUB_TOKEN` events cannot start required follow-up checks, use the
   approved existing `OPS_BOT_TOKEN` mechanism and test the real PR lifecycle.
7. GitLab file-variable names match the existing build templates, including
   `LOGGING_SSH_KEY_FILE` and `REGISTRY_READ_TOKEN_FILE` when live SSH logging is
   planned; `OPS_BOT_TOKEN` is protected/masked for reviewed operator MRs.

`tools/setup_live.py` and `tools/harden_repo.py` already implement GitHub remote
setup. They **do write remotely** when an owner runs them. They are intentionally
not called by the local planner. Read their documented effects and use approved
provider authentication only when you deliberately decide to apply those settings.
The GitLab component READMEs and CI templates remain authoritative for its provider
setup; there is no new claim of automatic GitLab provisioning.

## Release operations already available in the same interface

Use the existing **Fleet → Admin actions** section. Select an automation and choose
promotion, rollback, pause or resume. The composer computes the real registry
change against a copy, displays its diff and emits existing provider-authenticated
workflow inputs/commands and reviewed PR/MR links. It does not place a browser token
in the page or immediately deploy an edit.

Promotion advances through the existing dev/pilot/broad model. Rollback chooses an
existing immutable release; pause/resume change future-run policy. Provider branch
rules and `operator_access` must both authorize the real operation. A command shown
by a static page is not proof that the provider accepted or deployed it. Verify the
reviewed change and resulting endpoint behavior before wider rollout.

This development reused those release controls rather than replacing them. Tests
exercise real operation previews at different ring versions and verify invalid
policies, unsafe config, accidental credentials and detailed public-dashboard exposure
are rejected locally. No provider settings were applied by writing this tooling.
