# macOS installer for an existing automation

This extends the existing **per-automation installer** flow. It does not install a
separate workspace product. Windows continues through the current NSIS builder.

On a native Mac with the existing source checkout and reviewed build dependencies:

```
python -m pip install -r components/automation-builder/requirements-build.txt -e 'components/wrapper-core[native]'
python components/automation-builder/scripts/build_macos_installer.py --config build/build.json --out build/macos --framework-dir /trusted/native-framework --framework-sha256 TRUSTED_TREE_SHA256
```

The JSON config uses the same `automation`, `version`, `ring`, `registry_url`,
`wrapper_core_zip`, and `automation_zip` fields as `build_installer.py`. Payload
identity/version must match. Its descriptor must explicitly declare
`platforms: [windows, macos]` (or Mac only). Windows-only activities are not made
portable merely by packaging their files. Node automations require a native
framework tree with an approved deterministic SHA256, matching framework version,
exact Playwright pin and actual native Node CPU/OS. See `tools/desktop/README.md`
for trusted tree preparation; no unpinned remote runtime is downloaded.

The builder creates `<automation>-<version>-macos-<arch>.dmg`, `.sha256` and metadata
JSON. The DMG contains **that automation's app**, not a new management application.
Opening it copies the app to `~/Applications/AutoStation/<automation>.app` before
registering launchd, so ejecting the disk image does not break schedules. Per-user
payload/runtime/config/log data is stored under
`~/Library/Application Support/AutoStation/<automation>/`. It uses the existing
wrapper install/run/uninstall lifecycle and native macOS scheduler. Initial setup
bundles the payload for offline installation; later approved updates and the
kill-switch still come from the existing signed registry.

No shared logging token, registry credential or SSH key is embedded. Logs remain
local by default. Required private-registry or application credentials must be
enrolled by the user through native Keychain handling. Credentials are not accepted
as command-line arguments or stored in the release sidecar. Existing Windows
connected-installer behavior is unchanged.

Production builds use `--production` and require `MAC_SIGN_IDENTITY` plus
`MAC_NOTARY_PROFILE`, plus a pinned registry signing public key in the build config. The app is signature-verified, notarized and stapled before
creating and signing the disk image. Draft builds remain unsigned and metadata
always starts `verified: false`. Do not add a Mac download to the production catalog
until a clean Mac passes install, actual automation run, real launchd scheduling,
credential access, offline behavior, signed registry updates, upgrade, uninstall,
and browser/authentication cases relevant to that automation. Intel and Apple
Silicon are distinct build/qualification targets.

The application executable accepts `--uninstall` to invoke the existing lifecycle
cleanup and remove its own stable and previous app bundles. The installer
retains the previous app on replacement as `<automation>.previous.app`; test the
supported rollback procedure before deployment. macOS runs require the logged-in
GUI-session model of the current per-user runtime.

Download metadata belongs to each automation entry:

```yaml
installers:
  macos:
    arm64:
      version: "1.0.0"
      url: "https://github.com/OWNER/REPO/releases/download/installers-latest/automation-example-1.0.0-macos-arm64.dmg"
      sha256: "<actual digest>"
      signed: true
      verified: true
```

The existing Install tab and individual install guide show an OS dropdown with
Windows/macOS logos. Existing Windows `.exe` URLs are retained and labeled as
potentially unsigned development builds. Missing or unqualified Mac artifacts have
no active download link. Metadata is reviewed through the existing registry/GitHub
pipeline; presence of a boolean in JSON is not independent trust verification.

`--self-test` verifies bundled payload checksum/identity and native wrapper/framework
imports without copying the app, touching user data, registering schedules or running
the automation. `--install-only` installs and registers schedules without the explicit
first automation run; note that a due launchd schedule may still run after registration.
Neither mode replaces real clean-machine execution acceptance.

Mac artifact names include the SHA-256 of the final signed/unsigned DMG. A rebuild
with changed runtime or build inputs therefore gets a new URL even when the
automation payload version is unchanged. Reviewed qualification metadata continues
to reference the exact old bytes until a new artifact is independently approved.
