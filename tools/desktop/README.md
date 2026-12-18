# Local companion and shared native build helpers

The shipped installers remain the existing **per-automation** Windows `.exe` files
and matching macOS `.dmg` candidates in the same GitHub Releases pipeline. See
[the per-automation Mac builder guide](../../components/automation-builder/macos/README.md).
There is no separate companion-installer workflow or new management application.

For local source authoring, `tools/desktop/app.py` generates and serves the existing
Home | Install | Fleet | Docs shell using the real registry and existing Studio
server on localhost port 8765. Its Fleet authoring controls use the existing Studio
APIs, and `/studio` retains the existing wizard. Releases, permissions, approvals
and deployment remain in the established GitHub registry/pipeline architecture.

```
python -m pip install -e 'components/wrapper-core[native]' -e 'components/automation-studio[server]' -e components/automation-logging
python tools/desktop/app.py
```

The companion introduces no accounts or workspace database. Requests use the local
Studio request boundary; no token is placed in the URL. Native automation installer
packaging uses shared helper functions in `tools/native_bundle.py` to validate native
runtime inputs. Those helpers do not themselves qualify an automation for macOS.

Per-automation Install dropdowns read reviewed
`automations.<name>.installers.<os>.<arch>` records. Existing Windows URLs are
preserved. Mac links require signed, qualified metadata and real artifact digests;
missing, unqualified or unsupported targets have no active download link.

## Optional fully bundled Node/framework runtime

The per-automation macOS builder can include the native execution framework. Supply a complete
prebuilt framework tree from a trusted pinned build, containing `package.json`,
`index.js`, `lib/`, `node/node` (Mac) or `node/node.exe` (Windows), and
`node_modules/playwright-core/`. The framework version and exact Playwright pin
must match this checkout. Remove development `.bin` symlinks; no symlinks, special
files, secret-looking files or more than 1 GB/50,000 files are accepted.

Obtain the expected tree digest through your trusted build-artifact channel. To
calculate the stable digest during that trusted preparation step:

```
python tools/native_bundle.py --framework-digest-dir /path/to/native-framework
```

Pass that independently approved digest to the native build:

```
python components/automation-builder/scripts/build_macos_installer.py --config build/build.json --out build/macos --framework-dir /path/to/native-framework --framework-sha256 APPROVED_64_HEX_DIGEST
```

The build verifies the digest before staging and again over staged bytes, checks
framework identity and Playwright's exact version, and executes the staged native
Node to verify its actual operating system, CPU architecture and supported version.
No network download or floating dependency installation is performed. A Node automation cannot be packaged without this verified native input.
The browser itself is still the supported system browser; test that dependency and
its native authentication/profile behavior on the target OS. This option provides
the native runtime packaging path, not evidence of a successful browser run or
native code-signing/notarization acceptance. Production qualification remains false
until those final installer tests pass.
