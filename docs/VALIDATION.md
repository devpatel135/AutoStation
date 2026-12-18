# Implementation validation

This change extends the existing GitHub Pages theme, registry, Actions and
per-automation Releases. No replacement hosted application, identity database or
separate release system is included.

## Local automated results

Suite sweep using `python tools/test_all.py`, followed by affected-suite reruns
after integration fixes. Final cancellation/remediation verification also passed
102 cases after the suite sweep:

| Python suite | Passed | Skipped |
|---|---:|---:|
| Portable health-check automation | 1 | 0 |
| wrapper-core | 845 | 10 |
| automation-logging | 209 | 0 |
| automation-registry | 234 | 1 |
| automation-builder | 164 | 17 |
| automation-studio | 161 | 0 |
| hello-world example | 5 | 0 |
| invoice-router example | 7 | 0 |
| notifier example | 5 | 0 |
| tools, Pages and workflows | 531 | 3 |
| **Total** | **2,162** | **31** |

Both Node suites also passed: execution-framework 288 passed; certification-site
20 passed and 1 platform skip. The local environment was macOS ARM64, Python
3.15.3 and Node 24.24.0. The configured GitHub CI matrix remains the compatibility
gate for Windows/Linux Python 3.9/3.12 plus macOS Python 3.12; local success does not
assert that the changed workflows have already run on GitHub. The installed
FastAPI test client emitted one dependency deprecation warning.

Additional verification:

- Existing end-to-end walkthrough passed deterministic packaging, registry
  validation/promotion, simulated Windows VDI execution, retry, pause/resume,
  ingestion, diagnosis, dashboards and notifier output. Simulation explicitly
  identifies its fixture archives as Windows rather than weakening Mac guards.
- Generated final Pages site passed `tools/check_site.py`; existing four tabs,
  theme and CSP were retained. Browser inspection verified the per-automation OS
  dropdown and preparation of inputs for the existing GitHub Actions workflow.
  No actual remote workflow or production mutation was submitted by that check.
- Workflow structure, pinned-action checks, Python 3.9 syntax checks, secret
  scanning and `git diff --check` passed.
- Registry tests exercise new reviewed operations, scoped operator policies,
  pipeline-reference authorization, artifact metadata, URLs/hashes and XSS.
- Native tests isolate launchd, Keychain and signing boundaries; they include
  actual isolated wrapper CLI update activation, failed rotation/revocation
  recovery, platform mismatch protection and preservation of installed state.

## Actual macOS build

Built the read-only `automation-health-check` payload with wrapper-core `0.8.0`
using PyInstaller `6.22.3` and the pinned native TLS dependency. The real `.app`
and ARM64 `.dmg` were produced in temporary build storage. The app's `--self-test`
exited successfully, and the final content-addressed DMG filename/checksum matched.

Final draft SHA-256:

```
21f85ff7048f41e68b591fa86d930f4260689b36cd8fcff6d42eacbd1e7c6bee
```

This binary was **unsigned and unqualified** (`signed: false`, `verified: false`).
The self-test checks bundled code, payload identity/checksum and native imports;
it does not install into the user profile, register launchd tasks, access Keychain
credentials or execute the real installation lifecycle. No production download
record was enabled. Build tools emitted an `hdiutil` deprecation warning, although
the disk image was created successfully.

## Remaining release evidence

A real Windows installer build/run was not executed on this Mac. The existing
Windows CI smoke path remains in place, and the new Mac CI path builds eligible
automations and performs a safe bundled self-test. Signing/notarization, trusted
download, actual standard-user install, schedule firing, OS permission prompts,
real browser/SSO behavior, upgrade, vault rotation, uninstall, and independent
team acceptance require the checks in [shipping status](SHIPPING_STATUS.md).

The default certification automation remains Windows-only until its actual Mac
behavior is declared and qualified. The portable health check is explicitly
cross-platform and starts paused in the source registry; it must be released and
resumed through the existing reviewed workflow. These distinctions must remain
visible in release notes and must not be replaced by a claim that every item in
the original review is complete.

## Repository-readiness follow-up

No publisher identity is required for unsigned internal candidates. Both installer
workflow paths now default to dev. Development guidance distinguishes OS-user and
target-system authentication from repository identity and publisher signing.

- Studio's additional cases exercise bounded source ZIP import, text editing,
  stale-write rejection, deterministic export, path/secret/dependency-hook guards,
  local API boundaries, UTF-8/CRLF preservation and actual Python/transactional/Node
  scaffold registration.
- Qualification evidence and harness tests cover candidate identity, edited bytes,
  append-only records, native signature boundaries, opt-in mutation and failure
  cleanup. Native PowerShell parser testing was skipped because PowerShell is not
  installed here; its parser test runs when PowerShell is available.
- Actual unsigned ARM64 DMG evidence initialization/check completed without a
  signer identity. Output correctly remained `internal-candidate`, production
  unqualified, with all acceptance observations unperformed.
- Native Mac preflight completed against that artifact: checksum, standard-user
  context, absent candidate application/runtime and absent launchd job. No install,
  scheduler mutation, credential operation or payload execution was requested.
- Source-manifest Pages build passed the checker with deliberately unreleased
  automations and no fabricated installer links. Existing four tabs/theme remain.
- End-to-end offline lifecycle and both Node suites passed. The Node HTTP fixtures
  require local loopback access; restricted-sandbox failures were rerun with that
  access. An environment-sensitive logging test now explicitly isolates inherited
  Git header configuration rather than assuming a pristine developer shell.

Raw native preflight and candidate records remain in private temporary local
storage. They are not committed or represented as clean-machine qualification.
All development remains local; GitHub Actions and deployment settings have not
been changed remotely or executed by this follow-up.

## Integrated product follow-up

The final sweep passed every available suite. Final affected-suite reruns include
the wrapper after hold hardening and tools/registry/builder after native release
integration. The focused cancellation/remediation suite also passed102 cases. Platform skips remain
visible, including native PowerShell parsing on this Mac. No native user jobs or
credential store was changed by the automated tests.

- A new real flow connects Studio source import/edit/settings, deterministic ZIP
  export, actual builder packaging, registry publication/promotion/resume, two real
  wrapper child runs (saved defaults and overrides), control-state recovery,
  ingestion and the same four-tab Pages shell. No provider operation is performed.
- Native connection tests use a mock vault. Python/Node SDK tests consume reference
  metadata/defaults and reject invalid references. The Node credential SDK uses an
  explicitly captured local child pipe; no secret GET/broker endpoint was added.
- Actual browser inspection of the isolated existing-theme site created a Python
  project, loaded its registered source and saved non-secret defaults. It confirmed
  the distinction between authoring and installed credential profiles. The preview
  used temporary state and was stopped afterward; no vault operation was invoked.
- Exact-run cancellation includes signed control, expiry, denied-provider actions,
  reviewed PR/MR preparation, actual local payload termination and no retry/manual
  remediation restart. Cancelled outcomes do not advance named or legacy chains.
- Named pipeline fingerprints bind release versions/checksums as well as definition
  content. Promotion/rollback invalidates old queued lineage; start a fresh run.
- Real concurrent-process cache tests prove delayed older writers cannot lower the
  accepted replay floor or replace the highest coherent manifest/signature pair.
  Network fetch occurs outside bounded OS/thread locks; contention fails closed.
- Recovery tests use populated SDK queues, approval records and Studio SQLite state.
  Uncertain claims become needs_review in an inert quarantine; restores do not
  register jobs, install payloads or silently replay business effects.
- Offline onboarding validates desired provider settings only. Actual provider
  membership, Pages visibility, protections and PR lifecycle remain unverified.
- Final Pages check:50 HTML files, zero issues. Workflow checks:10; Python3.9 syntax
  checks:304 files; secret scan:564 files; pinned Actions and gitdiffcheck passed.
  Both the original offline walkthrough and the new authoring flow passed.

A fresh ARM64 health-check app/DMG built from the integrated source and its actual
non-installing `--self-test` exited0. Final DMG SHA256:

```
efa7304700719cf83120c1380a04e7bdac8e25c855c9873a31d7d08c0edceeef
```

It remains unsigned/unqualified. The final build included tzdata2026.6 and used
the staged wrapper on PYTHONPATH for complete collection; earlier collection
warnings were resolved. hdiutil still reported a deprecated image command, but the
artifact built and self-tested. This local build does not establish a clean
Windows/Mac install, target-system authentication, native vault or scheduled run.
The final DMG/checksum/sidecar also reside in the git-ignored local
`build/local-candidates/macos-arm64/` folder. No production menu was enabled.

Native framework release integration adds the supported ARM64 ZIP/sidecar to the
existing release job and immutable registry branch. Tests cover native probing,
determinism, actual CLI relative paths, malformed metadata/archives, immutability
and historical Pages regeneration without a native build. Windows archives remain
unchanged. No remote native framework job was dispatched and no Intel Mac output
is advertised. A sidecar is transport metadata; registry signing remains the trust
boundary after publication.

Unconfirmed payload termination now retains a local cancellation hold, blocks later
execution and cannot be silently dropped through recovery checkpoints. Successful
cancellation clears its transient hold. Failure-path tests exercise this behavior
without killing or altering any real user process.
