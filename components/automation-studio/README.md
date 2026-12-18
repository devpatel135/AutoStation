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
