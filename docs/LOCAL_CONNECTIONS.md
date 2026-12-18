# Local connections, defaults and GitHub source handoff

These controls are part of the existing Fleet authoring section in the local
Studio companion. They do not introduce another login, shared database or release
service. GitHub/GitLab review and release pipelines remain authoritative.

## Set up local connections

Load a registered source project under `~/autostation-projects`, expand Connections
and non-secret defaults, choose an alias and credential format, and enter its
credential. Store or rotate writes through the existing native OS credential
backend and verifies storage. The screen clears credential inputs and returns only
reference/readiness metadata; there is no credential-value GET endpoint. Delete
removes the current-profile vault entry before removing its source reference.
If native storage is unavailable, setup fails closed rather than using an
insecure environment or plaintext fallback. A failed setup leaves a visible
reference that can be retried; a failed deletion preserves the reference.

The source file `autostation.settings.json` contains only reference metadata and
explicitly non-secret scalar defaults:

```json
{
  "schema_version": 1,
  "connections": {
    "portal": {
      "kind": "username-password",
      "secret_ref": "local/automation-example/portal"
    }
  },
  "parameters": {"batch": "daily", "limit": 5}
}
```

Native values (including the username for paired credentials) are not stored in
this JSON, exports, handoff descriptions or HTTP responses. Known credential-like
parameter names and credential-bearing URLs are rejected. Arbitrary business text
cannot be perfectly classified automatically: parameters are for non-secret data
only, and source still needs review before export/publication.

## Source profiles and installed runtime profiles differ

The panel displays the current runtime profile path. Credentials belong to the
current OS user and runtime profile. In particular, macOS vault names include the
runtime-home namespace: provisioning source authoring does **not** provision a
separately installed automation app. Other users/machines also need independent
setup. Native values never travel with a source ZIP or checkpoint.

Choose Prepare installed-profile enrollment to generate prompt-only commands for
the actual installing account. On macOS use the installed automation app's
executable (`--module wrapper_core secrets credman-set`), adjusting its location if
it is not in /Applications. That executable selects its own runtime namespace.
On Windows use the installed embedded Python and AUTOMAGIX_HOME. Credentials are
entered at the hidden CLI prompt, never in a command argument or workflow input.
For paired credentials the existing CLI accepts a JSON username/password value
at that prompt. The prepare action performs no credential read or mutation.

Setup confirms native storage, not login to the target service. Real connector,
SSO, browser and native vault permissions must be tested under the executing user.

## Consume settings during execution

Python automations use the shared runtime helper:

```python
from pathlib import Path
from wrapper_core.activities import project_settings

settings = project_settings.load(Path(__file__).parent)
limit = settings.param("limit", 10)
portal = settings.credential("portal")
# Use portal.username / portal.password directly with the target SDK; never log them.
```

`param()` applies saved defaults below the existing wrapper's schedule/run
parameter overrides. `raw(alias)` returns a masked-repr raw credential through the
existing credential API; `credential(alias)` returns the existing masked paired
credential object. Only canonical references for this automation are accepted.

Node automations use the existing framework:

```javascript
const fw = require(process.env.AUTOMAGIX_FRAMEWORK_DIR);
const settings = fw.projectSettings.load(__dirname);
const limit = settings.param('limit', 10);
const portal = await settings.credential('portal');
// Use the returned value without logging or placing it in results/events.
```

The wrapper supplies its trusted Python runtime to the Node helper. Native reads
use a narrow validated SDK child process and a captured OS pipe: no secret goes
into argv, environment, Studio HTTP responses or broker logs. Windowed macOS
stdout redirection is bypassed with a direct captured fd write. Failures discard
child output and return a generic error. Development insecure-secret fallback and
unrelated cloud credentials are excluded from the child environment. This is
explicit SDK consumption in a trusted payload, not a promise that arbitrary user
code cannot log or misuse a credential it intentionally requests.

## Prepare source review without sending anything

Prepare existing GitHub source review asks for owner/repository, an existing clean
local checkout beneath your home directory, and a new codex/ branch. It returns
Bash and PowerShell command text only. No copy, git operation, push, PR or network
request is executed by this screen.

Generated commands check for a clean checkout, create a branch, copy only the
validated source/text files (excluding caches, dependencies and registration
markers), show the staged diff, and prepare commit/push plus a **draft** PR command.
Review and run only the desired commands after testing the automation. Existing
source files are updated; obsolete tracked files are not silently removed. Check
that the local checkout origin and chosen owner/repository are the intended
project before manually pushing. Secret references may be reviewed as source;
actual native values must be provisioned independently under the installed user.

The source digest guards stale settings edits and stale handoff preparation.
Native-vault enrollment and actual target connectivity remain separate from code
publication. No browser provider token or credential value is needed to prepare
the handoff.

## Record, review and run in the existing Fleet panel

Expand **Record and test reviewed source locally** in the desktop/local Studio
Fleet authoring section. Choose a new automation name, an HTTPS start URL without
credentials/query/fragment, and an installed supported Edge, Chrome or Playwright
Chromium browser. Explicitly confirm opening the recorder. This invokes the
existing `amx-record` CLI, with a disposable browser profile and a ten-minute
limit. Browser/Playwright dependencies must already be installed; the screen
never downloads dependencies, enters credentials, reuses your normal browser profile or
reads a native credential for recording. Authenticate manually in the new browser;
your enterprise browser/OS policies may still provide integrated SSO.
Close its window to finish, then choose **Refresh job outcome** to load the draft.

The UI's `--private-inputs` conversion omits typed values, unsupported raw code,
assertion text and navigation paths/queries/fragments. Omitted steps become
explicit throwing placeholders. Supported locator/click structure remains
editable. Selectors and visible labels can still contain confidential business
information: review every generated source file before export. This privacy mode
is specific to the local UI; existing CLI callers retain their previous behavior
unless they explicitly use `--private-inputs`.

Save source edits, choose **Dry-run** or **Run**, set a 1–120 second payload limit,
and confirm you reviewed and trust the source. The companion takes an exact
source-digest snapshot and invokes `wrapper_core.testing.run_payload` in a separate
process, using the existing broker/retry/watchdog/telemetry lifecycle in a private
throwaway profile. It does not install dependencies. Only lifecycle status, exit
code and item counts return to the page; raw output, arbitrary results, browser
state and temporary runtime artifacts are discarded. Required dependencies must
already be installed in the supported runtime. Run generated unit/business tests
separately through the prepared GitHub workflow as well.

This is **trusted code execution as your OS account**, not an OS sandbox. Source
can intentionally access files, networks or native credentials available to that
account. Dry-run safety depends on the automation honoring dry-run guards. Use
Run only against a target environment whose changes you authorize. One authoring
job runs at a time across companion processes. **Stop local job** uses the existing
runner's exact-run cancellation control for execution and process termination for
recording. Refresh until the outcome is final; stopping cannot undo external
side effects. Actual browser shutdown, enterprise SSO and native application
behavior still require qualification on each supported OS. Job summaries are
local to the companion session; abnormal OS/process termination can leave private
`.job-*` folders beneath `~/autostation-projects` for manual cleanup after confirming
no job is still running. They are never included in source listings or exports.

## Passive assets and dependencies

Source ZIP imports remain bounded to 700 KB compressed, 750 KB expanded, 100
files and 250 KB per file. Existing supported UTF-8 text files remain editable.
Binary import additionally accepts **static 8-bit, non-interlaced PNG** files under
`assets/`, with bounded dimensions, validated structure/checksums/pixel stream and
no metadata or animation chunks. Other binary formats, executable archives,
install hooks, dependency folders, symlinks and unsafe paths remain unsupported.
This intentionally bounded support is not a general document/archive importer.
PNG files are read-only in the text editor; their exact bytes are preserved in
exports, alongside `autostation.assets.json` size/media/digest metadata. No image
preview or embedded asset execution occurs.

Use **Reviewed dependency declarations** to save metadata such as:

```json
{"schema_version":1,"python":{"requests":"2.32.3"},"node":{}}
```

`autostation.dependencies.json` accepts at most 30 simple package names per runtime
with exact three-part versions. URLs, ranges and install hooks are refused.
Saving/importing it does not perform resolution, vulnerability approval, network
access, `pip`, `npm`, or lifecycle scripts. Review and provision dependencies using
your team's existing controlled build/runtime process before local execution.

## Immutable team drafts

Export reviewed source as the deterministic ZIP and copy the displayed **ZIP
SHA-256** into your existing GitHub draft PR/review description or tracked draft
manifest. A recipient obtains that reviewed artifact through their normal
repository access and enters its digest in **Reviewed draft ZIP SHA-256** before
importing. A mismatch is rejected before materialization. Import never overwrites
an existing local project; use a new local name through a reviewed descriptor
change or reconcile changes through Git first. Export preserves binary assets,
reference metadata and declarations, and excludes native credential values,
registration markers, caches, Git metadata and installed dependency directories.

This provides immutable reviewed draft exchange and the existing prepare-only
GitHub handoff commands. It does not provide simultaneous team editing, automatic
merges, background synchronization or provider tokens in the browser. Source
digest checks guard local stale saves/runs; repository branch protection and
reviews govern shared changes and eventual publication.
