# AutoStation Studio

Studio is the existing local design wizard. Run `python tools/amx.py studio`
from a source checkout. It binds only to loopback; authenticated shared team
management remains in the existing GitHub Pages, registry, and reviewed Actions workflows; this API is never a shared team server.

Sessions (including context snapshots, clarifications and completed step results)
are persisted in `~/.autostation/studio.db`. Set `AUTOSTATION_STUDIO_DB` to choose
another local database. Do not store it on a synchronized/network drive. Deleting
a session removes its saved design data. Context can contain project information;
protect this user account and include the database in your data-retention policy.

`--project <directory>` adds automation.yaml, project.yaml and README.md to the
context (bounded to 8,000 characters per file, no symlink files). Scaffolded
projects preserve version/timeout and the contract's schedule, LLM and output
configuration. The scaffolder rejects invalid project names and output escapes.
Verification can be explicitly enabled with `no_verify: false`; generated code
still requires target-system implementation and tests before release.

The Python package includes the wizard assets. The scaffold bridge also requires
the platform tools/templates resource tree; installing this package alone is not
a complete desktop distribution. Desktop packaging must bundle those resources
and use the desktop script-execution entrypoint when running a frozen executable.

## Local source projects

The existing Fleet authoring panel imports source ZIPs, lists registered local
projects, edits existing source/text files and exports deterministic ZIPs. It only
manages projects beneath `~/autostation-projects`; changes remain local until your
normal GitHub PR/release flow. Import does not execute code or install dependencies.

A ZIP needs `automation.yaml` at its root with a Python or Node entrypoint. Bounds:
100 UTF-8 text files, 250 KB each, 750 KB expanded, 700 KB compressed, and ASCII
relative paths. Text browser assets are preserved. Arbitrary repository layouts,
binary assets, traversal, symlinks, case collisions, private-key/known secret files,
package lifecycle scripts and Python build hooks are refused. Export omits caches,
Git state and dependency directories. These checks cannot identify every secret
embedded in business source; review all contents before sharing.

Digest-based saves reject stale revisions and replace files atomically. Imports
never overwrite an existing project. Only registered projects are editable; source
generation outside the managed root remains available but does not grant arbitrary
home-file editing. Invalid registered projects display an error without hiding the
other projects. Standard Python/transactional/Node templates are covered by real
registration/export tests.

API: `GET /api/local-projects`, `POST /api/local-projects/import` with a base64 ZIP
in archive_base64, `GET /api/local-projects/<name>`,
`PUT /api/local-projects/<name>/file` with path/content/digest, and
`POST /api/local-projects/<name>/export`. Existing local-host/origin/header checks
apply. No project API publishes a release or bypasses GitHub approval.

## Native connections and source handoff

The same authoring panel provides native vault setup/deletion, reference-only project
settings and non-secret parameter defaults. Runtime Python/Node helpers consume
these settings beneath schedule/run overrides. Source setup is **not** installed
runtime-profile enrollment, especially on macOS; prepare-only prompt commands are
available for the actual installed app. Source PR handoff produces manual commands
only, never copies/pushes/sends. See [local connections](../../docs/LOCAL_CONNECTIONS.md)
for the exact APIs, namespace boundaries, consumption examples and remaining limits.
