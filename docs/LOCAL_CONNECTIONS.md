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
