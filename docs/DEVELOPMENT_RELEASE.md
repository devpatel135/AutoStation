# Preparing a GitHub development release

Signing identities are not required to develop AutoStation or build an internal
candidate. The existing Pages site, registry, Actions and per-automation installers
remain the delivery path. No additional hosted service is needed for these changes.

## Build and review without signing

1. Review the source changes and run the regression checks in `VALIDATION.md`.
2. After the repository owner pushes, use the existing **installers** workflow.
   Select an automation that declares the target platform, and use the **dev**
   ring. Both native build paths default to dev; pilot/broad are deliberate inputs.
   The workflow needs its existing repository environment configuration, but no
   macOS signing secrets for a development build.
3. Collect the native `.exe` or `.dmg`, SHA-256 sidecar and workflow evidence from
   the workflow artifacts/release. A successful build is candidate evidence, not
   proof of a successful installation on another computer.
4. For an approved internal pilot, distribute the exact candidate and checksum
   directly to the testers. Mac candidates remain outside the qualified Install
   menu until their reviewed metadata passes the existing signing/verification
   gate. Windows legacy downloads remain explicitly development builds.
5. Record native test results with the [qualification tools](QUALIFICATION.md). Failed, skipped and
   unavailable checks stay visible. Do not change `signed` or `verified` to true
   merely to enable a download button.

This Mac can build and self-test its native architecture. Windows Actions can build
and smoke-test Windows candidates after a push. Neither result proves that a
managed end-user machine will permit installation, browser access or scheduling.
The repository can be ready for that exercise while external qualification is
still pending. Do not disable OS security protections to make a test appear to pass.

## Use the installing user's identity

The installer and automation runtime operate in the installing user's account.
Windows uses per-user tasks and DPAPI; macOS uses per-user launchd and Keychain.
They do not require a new shared AutoStation OS account. Interactive automation
requires the supported signed-in user session; logging out or sleeping the device
can prevent scheduled work. This is not an unattended server execution service.

An automation may use an existing approved browser session or native integrated
login **when its target application and activity support it**. Browser automation
can use a dedicated profile, so signing into the user's everyday browser does not
necessarily sign in the automation profile. First-run authentication, MFA, consent
and session expiry still belong to the target system. Configure and test each
connector explicitly; there is no universal mechanism to reuse every logged-in
application credential. Do not copy cookies, scrape passwords or embed personal
credentials in installers, registry fields, workflow inputs or pipeline parameters.

GitHub/GitLab login governs repository changes and workflow operations. Keep using
the provider's authenticated UI or CLI and reviewed role policy. It does not grant
an automation permission to access unrelated business systems. Removing repository
access also does not instantly terminate an already-running endpoint process or
revoke a target-system session; revoke those identities at their respective owners.

## Add publisher signing later

An OS login and a GitHub login are not publisher-signing identities. A development
or self-signed certificate does not establish public publisher trust.

For macOS production builds, provision an organizational Developer ID identity and
notarization profile, then use the existing builder's `--production` option with
its required pinned registry key. Apple documents the distribution and notarization
process at [macOS distribution](https://developer.apple.com/macos/distribution/)
and [notarization](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution/).

For Windows, integrate the organization's approved Authenticode signing service or
a suitable public-trust service, then verify the actual final installer signature.
Microsoft describes [Artifact Signing trust models](https://learn.microsoft.com/en-us/azure/artifact-signing/concept-trust-models).
Signing requires a separately authorized identity; keep its credentials in the
provider's protected release environment, never in source or browser code.

After signing, qualify the exact final artifact bytes and publish reviewed installer
metadata. See `SHIPPING_STATUS.md` for the remaining real-world acceptance checks.
