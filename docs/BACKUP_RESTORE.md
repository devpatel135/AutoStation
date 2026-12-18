# Endpoint and local Studio recovery checkpoints

`tools/state_backup.py` supports bounded, validated recovery of endpoint control state and local Studio design sessions. It does not clone a machine, execute imported code, register jobs, restore browser sessions, or contact a credential store. The existing GitHub/GitLab registry remains the authority for packages and release approvals.

Before endpoint backup/restore, stop its scheduled jobs and local workers yourself, close any source files being edited, and acknowledge `--quiesced`. Any discovered endpoint run lock causes refusal, including stale locks: investigate them rather than deleting them automatically. This acknowledgement does not stop native jobs or prove that another process cannot start; a maintenance window is required. Studio export separately supports a live **committed** SQLite database through SQLite's consistent online backup API. Uncommitted changes are not copied.

```sh
python tools/amx.py backup --endpoint /path/to/runtime-home --out /secure-local-storage/endpoint.zip --quiesced
# Optional explicit consent to include potentially sensitive Studio business text:
python tools/amx.py backup --endpoint /path/to/runtime-home --studio-db /path/to/studio.db --include-studio-business-data --out /secure-local-storage/endpoint-and-studio.zip --quiesced
python tools/amx.py restore /secure-local-storage/endpoint-and-studio.zip --to /new/offline-profile --quiesced
```

On Windows the endpoint is normally `%LOCALAPPDATA%\AUTOMAGIX`. Mac per-automation homes are under `~/Library/Application Support/AutoStation/<automation>`. Studio defaults to `~/.autostation/studio.db`; use the actual configured `AUTOSTATION_STUDIO_DB` path. Choose an owner-controlled local backup destination with adequate space; output and restored files are restricted to the current owner. Checkpoints are **not encrypted**, and their hashes are integrity checks rather than proof of an authorized publisher. Protect and transfer them under your team's business-data policy. The tool refuses existing output files and source/destination symlinks.

## Preserved state

- Deployment ring and allowlisted non-secret connection metadata, including pinned registry public keys. URL credentials/query strings and logging destinations are removed; review and reconfigure connectivity before use.
- Consumed trigger IDs and signed registry sequence/timestamp high-water marks. Explicit replacement merges consumption records and retains the strongest existing replay floors; it refuses a conflicting pinned trust set or registry authority.
- Installed component/automation **version inventory** under `recovery/installed-inventory.json`. Runtime `state/installed.json` starts empty because no package is falsely claimed present.
- Optional Studio session IDs, goals, design-step results and clarifications. SQLite is snapshotted consistently, then only the supported session fields are reconstructed; unrelated tables and raw context caches are excluded. Context must be refreshed in Studio before new model work.
- Credential-reference **names only** from the endpoint secrets directory. Values, DPAPI/Keychain markers and vault contents are not read into the checkpoint. Native credentials remain machine/user/profile-bound and must be provisioned through approved setup on the recovered host.

Goals, design results and clarifications can contain business data or user-entered secrets. The explicit Studio consent flag is mandatory. Known credential field names, bearer tokens, private-key blocks and common assignment forms receive best-effort redaction, but no generic text filter can prove that arbitrary business text contains no secrets. Inspect the checkpoint's business content in a secure environment before moving it; never enter credentials into Studio goals or descriptions. A source project should store only connection references, never values.

## Deliberately excluded

No vault values, DPAPI blobs, browser cookies/profiles, session tokens from credential stores, raw run logs, evidence, executable payloads, binaries, dependency folders, arbitrary business databases or raw Studio context pages are exported. Built-in queue/approval records require the separate explicit option below. Arbitrary source/project directories are not a supported checkpoint input; preserve reviewed source through your existing Git repository or the validated local project export workflow. This is a bounded control/design-state checkpoint with optional supported business records, **not a full machine or arbitrary-database backup**.

## Recovery procedure

1. Restore into a new, offline profile with no scheduler or running worker pointing to it. No native job is created by restoration.
2. Review `recovery/re-enrollment.json`, the saved version inventory, registry URL and pinned trust keys. Re-provision native credentials under the correct OS account/profile; references are not portable credentials.
3. Reinstall the supported runtime and approved automation versions from the trusted registry/installer path. Package integrity/signature and normal promotion rules still apply. Do not copy an old browser profile or bypass registry replay protection to make a rollback work.
4. Point local Studio at the restored database only after closing its old instance: `AUTOSTATION_STUDIO_DB=/new/offline-profile/studio.db`. Reload current context before continuing authoring.
5. Validate local configuration, run a reviewed portable health check, and explicitly re-enable native schedules through the normal installer/runtime once the profile is ready.

Restoring over an existing target is refused by default. `--replace` is restricted to quiesced endpoint/control-state targets without any nested `*.db*` files. An existing Studio database is never replaced in place: restore to a new profile. Replacement validates and stages everything first, atomically moves the old target to a sibling `.previous-<id>` directory, then promotes the new profile. If promotion fails, the old target is restored. The prior profile remains available after success; it may contain old credentials and requires deliberate retention/removal. No previous profile is deleted automatically.

The archive format accepts only four named, bounded JSON members (endpoint, optional Studio/business records, and manifest) with an inventory/digests; it rejects traversal, duplicate entries, symlinks and oversized expansion. Restoring an archive never extracts arbitrary paths or executes its contents. Real cross-machine recovery, native credential re-enrollment and application qualification still require a documented operator exercise; unit tests are not proof of that exercise.

## Optional built-in queue and approval business records

Add `--include-business-state` only with explicit permission to back up business records. The default control checkpoint excludes them. Supported inputs are **only** built-in `data/queues/*.db` databases matching the SDK's exact `items` column/type/key schema (plus SQLite's sequence table), and the SDK's JSON task records under `state/approvals`. Approval tasks are JSON in this implementation, not a second SQLite database. Foreign tables, views, triggers, schemas, symlinks, oversized databases, approval update locks and excessive records are refused.

Queue databases use SQLite online backup to obtain a consistent committed snapshot, then export bounded structured rows. No opaque database pages are put in the archive. Supported limits are 50 queues, 10,000 rows per queue and 1,000 approval tasks, still subject to the archive member/total limits. Known credential-named business fields are redacted; the arbitrary-text caveat above still applies. Only reviewed metadata belongs in payloads; secrets belong in the native vault.

Restored business data goes to **`recovery/business/`**, never the runtime's live queue/approval paths. Queue databases are reconstructed using the installed SDK's trusted schema, not imported SQL. An `in_progress` claim becomes `needs_review`, with a reason requiring external-effect reconciliation, and its original status is recorded in `RECONCILIATION.json`. It is never automatically requeued. Other row states are preserved inside the quarantined database. Approval decisions and pending tasks remain quarantined and do not activate or approve anything in the running application.

An operator must reconcile uncertain external effects against the actual target system, identify which records can safely resume, and deliberately import/promote reviewed data using the SDK or existing process. Do not rename/copy the entire quarantine tree into live runtime state. Restoration itself does not start a worker or make any record eligible in the active profile. Populated-state/restart tests demonstrate these bounded semantics; they do not replace the independent recovery qualification exercise.

Unresolved `state/cancellation-holds` block checkpoints/replacement. Verify worker
termination and external effects before clearing a hold; recovery must not silently
discard that protection and allow uncertain work to restart.
