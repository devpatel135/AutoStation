# Implementation validation

This revision extends the existing GitHub Pages shell/theme, registry, Actions,
GitLab templates and per-automation installer paths. No replacement hosted control
plane or tenant database is introduced. All changes remain local; no provider
settings, workflows or releases were changed remotely.

## Local automated results

Final complete run of `python tools/test_all.py`, including final release-version
consistency checks:

| Python suite | Passed | Skipped |
|---|---:|---:|
| Portable health-check automation | 1 | 0 |
| wrapper-core | 881 | 10 |
| automation-logging | 249 | 0 |
| automation-registry | 268 | 1 |
| automation-builder | 164 | 17 |
| automation-studio | 174 | 0 |
| hello-world example | 5 | 0 |
| invoice-router example | 7 | 0 |
| notifier example | 5 | 0 |
| tools, Pages and workflows | 558 | 3 |
| **Total** | **2,312** | **31** |

Node execution-framework: **289 passed**. Certification automation: **20 passed,
1 skipped**. Temporary loopback test servers require normal local networking;
a restricted-sandbox attempt was rerun successfully with that permission.
The local environment was macOS ARM64, Python 3.15.3 and Node 24.24.0. The Studio
test client emitted one dependency deprecation warning. Skipped native/optional
checks are not claimed as successful physical-device qualification.

The configured CI matrix remains the Windows/Linux and Python 3.9/3.12
compatibility gate. Local tests do not establish that the modified workflows have
run on those providers or operating systems.

## What the regression checks establish

- Real Ed25519 signing/verification with isolated native-vault adapters; enrolled
  device/host/ring/automation scope, mutation/replay rejection, current revocation,
  canonical timestamp handling and signed-spool retry behavior.
- Per-user native/GitHub CLI logging enrollment, credential rotation rollback,
  explicit cleanup, fail-closed backend selection and destination confinement.
  Public installer workflow tests verify no shared logging credential is embedded.
- Authenticated pipeline conditions, bounded scalar mappings, public classification,
  exact provider-reviewed approvals/rejections, release/enrollment-bound digests,
  restart deduplication and GitHub/GitLab checkpoint conflict handling. A dry run
  performs neither remote nor local writes. Provider APIs are test doubles.
- Public aggregate builds are scanned byte-for-byte for injected private host,
  user, parameter and result values. Detailed previews fail the public upload
  gate; CI rejects private preview mode. GitLab templates use aggregate publication
  and keep private observations out of portal arguments. Detailed operational
  issue synchronization refuses a destination not confirmed private by the API.
- Current-user private snapshot import enforces path/size limits, ignores source
  code, preserves the prior view after denied access and serializes refreshes.
  Tests use a fake download; no actual user's provider account was exercised.
- Recorder capture, private-input conversion, digest-bound source test/dry-run,
  cancellation/time bounds, private-stage cleanup, pinned dependency declarations,
  passive PNG preservation and immutable team ZIP handoff. Native browser capture
  is isolated/mocked; source execution is trusted OS-user code, not an OS sandbox.
- Existing end-to-end walkthrough passed deterministic packaging, registry
  validation/promotion, simulated Windows VDI lifecycle, retry, pause/resume,
  ingestion, diagnosis, dashboards and notifier output. This is a simulation.
- Generated existing Pages site passed public upload checks (53 HTML files), with
  its theme and four-tab layout retained. Ten GitHub workflows, 331 Python syntax
  files, pinned actions, credential-pattern scanning and `git diff --check` passed.

Runtime releases advance to wrapper-core **0.9.0** and execution-framework
**0.5.0** so the immutable artifact publisher can append new packages instead of
attempting to overwrite prior versions. Logging and Studio package metadata move
to **0.2.0**. Version declarations and framework lock metadata agree.

## Actual unsigned macOS candidate

Built automation-health-check 0.1.0 with wrapper-core 0.9.0, PyInstaller 6.22.3,
native TLS support and the final source. The real ARM64 app and DMG were created;
the bundled app's `--self-test` succeeded and its content-addressed filename and
sidecar checksum were verified. A copy remains in ignored local storage at
`build/local-candidates/macos-arm64/`.

SHA-256:

```
3b3e9b167567e492191bb597bc101d2fcdbab7cffa9e311075684f7fd4ed17f9
```

The candidate is **unsigned and unqualified** (`signed: false`, `verified: false`).
The self-test checks bundled payload identity/checksum and imports; it does not
install, register launchd jobs, prompt Keychain or exercise the actual installation
lifecycle. The builder emitted an hdiutil deprecation warning but produced the
image successfully. No qualified download record was enabled.

## Remaining qualification

Signing identities are deferred as requested. No actual Windows installer run,
clean-machine install/upgrade/uninstall, native credential enrollment/rotation,
provider ACL/branch/CAS round trip, real browser/SSO, enterprise proxy/certificate
integration, independent-team pilot or business-effect reconciliation was performed.
Those actions require real machines, accounts and target systems. Previously
published installers may still contain shared credentials: owners must revoke them
remotely; a source change cannot remove secrets from downloaded binaries.

See [shipping status](SHIPPING_STATUS.md) for feature traceability and remaining
owner acceptance. Authenticated Git-native gates are not a distributed workflow
transaction engine; signed logs cannot prove exactly-once external effects.
