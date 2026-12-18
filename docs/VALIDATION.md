# Implementation validation

This change extends the existing GitHub Pages theme, registry, Actions and
per-automation Releases. No replacement hosted application, identity database or
separate release system is included.

## Local automated results

Final frozen-source run of `python tools/test_all.py`:

| Python suite | Passed | Skipped |
|---|---:|---:|
| Portable health-check automation | 1 | 0 |
| wrapper-core | 822 | 10 |
| automation-logging | 202 | 0 |
| automation-registry | 219 | 1 |
| automation-builder | 164 | 17 |
| automation-studio | 112 | 0 |
| hello-world example | 5 | 0 |
| invoice-router example | 7 | 0 |
| notifier example | 5 | 0 |
| tools, Pages and workflows | 445 | 2 |
| **Total** | **1,982** | **30** |

Both Node suites also passed. The local environment was macOS ARM64, Python
3.15.3 and Node 24.24.0. The configured GitHub CI matrix remains the compatibility
gate for its Windows/Linux and Python 3.9/3.12 targets; local success does not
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
