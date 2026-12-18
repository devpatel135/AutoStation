# Internal candidates and optional production qualification

Unsigned internal builds and source/GitHub readiness do not require publisher
signing identities. `tools/qualification.py` is an optional local evidence helper,
not a new audit platform or a prerequisite to development.

## Current Mac: unsigned candidate

Keep qualification evidence **outside the repository and outside shared OneDrive
source folders**. Logs can contain user names, device paths, account identifiers or
business data. Use a private local directory, inspect/redact evidence before
recording its digest, and do not commit raw evidence.

Use the actual installer built by the existing per-automation workflow:

```bash
AUTOSTATION_CANDIDATE="/path/to/the/actual-content-addressed-installer.dmg"
AUTOSTATION_QUAL_ROOT="$HOME/Library/Application Support/AutoStation/Qualification/health-macos-$(date +%Y%m%d-%H%M%S)"
python tools/qualification.py initialize --root "$AUTOSTATION_QUAL_ROOT" \
  --artifact "$AUTOSTATION_CANDIDATE" \
  --automation automation-health-check --version 0.1.0 --os macos --arch arm64
python tools/qualification.py check --root "$AUTOSTATION_QUAL_ROOT" \
  --artifact "$AUTOSTATION_CANDIDATE"
```

Choose the actual artifact/version/architecture. Default channel is `internal`.
No signer identity or credential is requested; no native verifier runs by default.
Status returns `internal-candidate`, `production_qualified: false`, and explicit
failed, blocked and unperformed check lists. Internal status exits zero when
artifact/evidence bytes are intact. It does **not** claim acceptance is complete or
enable production download links.

Initialization binds artifact SHA256, size, filename, automation, version and
OS/CPU to a candidate ID. Different bytes require a new candidate directory;
existing evidence is never silently reset or overwritten.

For optional native exercises, see [`tools/qualification/README.md`](../tools/qualification/README.md).
Those harnesses default to preflight and never automatically pass the full checklist.

## Record actual observations

Copy genuine, appropriately redacted logs, native-harness reports or screenshots
under the candidate's `evidence/` directory. Reference relative paths below that
directory. Empty files, symlinks and escaping paths are rejected. Never record keys,
passwords, tokens or private customer data. Preserve private originals separately
if your team's retention policy requires them.

An unavailable clean-machine check should be recorded as blocked, for example:

```bash
sw_vers > "$AUTOSTATION_QUAL_ROOT/evidence/host.txt"
uname -m >> "$AUTOSTATION_QUAL_ROOT/evidence/host.txt"
python tools/qualification.py record --root "$AUTOSTATION_QUAL_ROOT" \
  --check acceptance01 --status blocked --observer "$USER" \
  --observed-outcome "Only the development Mac is available; a clean independent install has not been exercised." \
  --evidence host.txt
```

The twelve check IDs correspond to `SHIPPING_STATUS.md`:

| ID | Required actual observation |
|---|---|
| acceptance01 | Downloaded clean install on advertised OS/CPU |
| acceptance02 | Provider permission denial and revocation |
| acceptance03 | Create/import and actual supported automation execution |
| acceptance04 | Restart persistence and credential confidentiality |
| acceptance05 | Dev/pilot/broad approval and rollback |
| acceptance06 | Supported pipeline dependency/failure/approval behavior |
| acceptance07 | Crash/disconnection and uncertain external effects |
| acceptance08 | Pause/cancel limitations, rollback and identity revocation |
| acceptance09 | Native credential and registry signing-key rotation |
| acceptance10 | Populated upgrade and backup/restore |
| acceptance11 | Uninstall without harming another automation |
| acceptance12 | Independent-team onboarding and incident exercise |

Record `pass` only after genuinely observing the named behavior, describing the
outcome and preserving meaningful evidence. Missing capabilities or machines remain
failed, blocked or unperformed. A native-harness report supports individual cases;
it does not automatically prove all twelve checks.

Events are numbered, created without overwrite, hash chained and bound to evidence
SHA256/size. Changed evidence fails validation. Follow-up observations append events
and use new log files rather than rewriting already referenced evidence.

## Optional later production gate

Once real publisher identities and target machines exist, initialize a separate
candidate with `--channel production --expected-signer PUBLIC_IDENTITY`. The expected
identity is the approved 10-character Apple Team ID or Windows certificate
thumbprint, **not** a secret key or login credential. Do not invent an identity or
substitute a self-signed certificate for public platform trust.

Production checks run only on the advertised native OS/CPU. They invoke `codesign`
with the expected Apple publisher requirement and Gatekeeper `spctl`, or Windows
`Get-AuthenticodeSignature` requiring Valid status and the expected publisher.
Actual command outputs are retained and artifact bytes are checked again afterward.
A metadata `signed: true` boolean cannot satisfy this check; `record` cannot pass
it manually.

Production checks exit nonzero while a required check is failed, blocked or
unperformed. Even a complete local report needs independent release review. The
tool never signs, queries signing credentials, executes an installer, registers a
schedule, changes registry/download metadata or pushes to GitHub.

## Limits

This is local integrity checking, not a signed attestation or an identity service.
A person controlling the whole directory can rewrite it and recalculate hashes.
Independent reviewers must inspect authentic native outputs and preserve the
candidate ID/final digest separately if stronger traceability is needed. Unit tests
use labeled fixture artifacts and mocked verifiers, never production evidence.

With only this Mac and no signing identities, Windows/independent-machine behavior
and publisher trust remain unperformed or blocked. Those are later distribution
gates, not blockers to committing source or testing unsigned internal candidates.
