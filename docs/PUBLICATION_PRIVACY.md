# Public monitoring and private operational detail

The existing Pages application publishes aggregate telemetry by default.
`components/automation-registry/publication.policy.json` sets telemetry to aggregate
or none and bounds retention_days. Missing policy defaults to none; malformed
policy fails closed. Output includes global run/status counts, current-enrollment
authentication counts and coarse freshness. It omits hosts, users, parameters,
results, events and evidence. Device signatures are checked against current
registry enrollment rather than trusting uploaded flags.

Analytics run privately to advance approved pipelines. Raw dashboards/exceptions
are not copied into public output. Pipeline state is checkpointed with compare-and-swap
before signing. Output mapping requires reviewed public classification.

Worker registry/catalog/source metadata remain public. Keep confidential values
out of static parameters and workflow inputs. This boundary does not encrypt source
or registry configuration. Host hashes are pseudonymous rather than encryption.

## Detailed views with your account

Use the approved GitHub CLI signed in as yourself. Your provider permissions govern
access to private logs; no provider token goes to browser JavaScript.

```sh
python tools/amx.py private-fleet sync --logs-repository YOUR-TEAM/AutoStation-logs
python tools/amx.py private-fleet serve --port 8765
```

Open `http://127.0.0.1:8765/`. The same four tabs/theme/authoring remain. Sync again
to refresh. Select your current reviewed local registry with sync's --manifest;
update it before interpreting revocation. This is a snapshot, not a live feed.

Downloads are bounded; only known telemetry paths are ingested. Archived code never
executes. Outputs stay under `~/.autostation/private-fleet`, restricted to the OS
user. Failed refresh preserves the prior preview. Automatic cloud diagnosis is
disabled for real-data site builds. Existing diagnostic tools remain available.

This does not protect against other code running as that OS user. Keep private
snapshots outside shared OneDrive/public source folders. Source execution and vault
enrollment retain their explicit LOCAL_CONNECTIONS trust boundaries.

## Publishing and alert checks

Detailed --local-preview builds carry .autostation-local-preview and fail
`check_site.py --for-publish`. Publishing CI refuses local detailed builds. Do not
remove the marker to bypass data controls.

Health requires provider-confirmed private issue destinations before syncing
operational issues. Configure AUTOSTATION_OPS_ISSUES_REPOSITORY and, only if needed,
a protected OPS_ISSUES_TOKEN for that approved destination. Public/unverified
repositories receive no operational issue reads/writes. Public installer canary
issues do not consume private fleet telemetry and retain their existing path.

Receipt caches contain hashes only, not raw telemetry; protect their integrity in
CI. An endpoint-writable receipt DB is not authoritative. Pipeline state handles
decision deduplication; neither mechanism proves exactly-once external effects.

A private input repository does not make generated Pages private. See
[GitHub Pages visibility](https://docs.github.com/en/enterprise-cloud%40latest/pages/getting-started-with-github-pages/changing-the-visibility-of-your-github-pages-site)
and [GitLab Pages access control](https://docs.gitlab.com/user/project/pages/pages_access_control/).
Those provider features are not enabled by local code or a plan checkbox. The
current-user companion supports detail without an additional hosted service.

## Retained GitLab template

The logging template uses the same aggregate projector for Pages, keeping the
existing dashboard theme. Raw reports and checkpoint observations remain job
artifacts restricted with `artifacts:access: developer`. This setting alone does
not prevent all CI job-token access: repository owners must also restrict project
CI/CD visibility to members and review job-token permissions. Keep the logs
project private. These are provider settings that a local code change cannot
apply or certify. See [GitLab artifact access](https://docs.gitlab.com/ci/yaml/#artifactsaccess).

The current-user `private-fleet` download helper targets GitHub. GitLab teams can
use an approved private checkout and the existing `build_site.py --local-preview`
path locally; the preview marker is rejected by public upload checks.
