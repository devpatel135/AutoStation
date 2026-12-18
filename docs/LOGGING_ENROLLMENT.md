# Per-user log upload enrollment

Public downloadable installers keep logs locally by default. The public installer workflow supplies no shared logging or registry credential to the executable. Device telemetry signatures establish provenance; they do not make an upload token confidential or grant upload access.

An operator can enroll the current OS account and AutoStation profile after installation. Use the installed wrapper command (or `python -m wrapper_core` in a source environment):

```console
python -m wrapper_core logging-enroll --repo your-team/private-logs
python -m wrapper_core logging-enroll --repo your-team/private-logs --from-gh
python -m wrapper_core logging-enroll --repo your-team/private-logs --backend github-cli
```

The first command reads a personal credential through a hidden terminal prompt and stores it in Windows Credential Manager or macOS Keychain. `--from-gh` explicitly captures the current user's GitHub CLI credential into that native store. `--backend github-cli` instead obtains the current CLI credential for each upload, without copying it to AutoStation's vault. Log in with `gh auth login` yourself first. There is no browser token extraction. Tokens never appear in command arguments or command output. `--home <profile>` selects a specific local profile.

Enrollment configures the existing `github-api` transport and repository. Enrolled credentials are restricted by the runtime to that configured repository on `https://api.github.com`; HTTP redirects are refused. Changing the destination requires enrollment again. Grant the credential only the GitHub repository permissions required by the existing Contents API transport, preferably for a dedicated private logs repository. GitHub Contents write access can also permit reading its contents: this feature does not create a write-only ingestion service. Each team's repository permissions and membership remain authoritative. CLI credentials can carry broader permissions than a dedicated repository-scoped token.

```console
python -m wrapper_core logging-enroll --forget
python -m wrapper_core logging-enroll --cleanup-pending
```

Forgetting first disables remote uploads, then deletes the native credential when applicable. It never logs the user out of GitHub CLI. Failed native deletion retains a reference-only local cleanup file; `--cleanup-pending` retries deletion. Failed configuration writes preserve the existing enrollment; unsuccessful rotation removes the newly created credential. Final uninstall of a profile's last automation also removes its enrollment. Revoke the token separately on GitHub if it is no longer needed; local deletion does not revoke remotely.

Configured enrollment fails closed when its credential/backend is unavailable: it never falls back to an environment token or an old DPAPI blob. Unconfigured legacy deployments retain legacy read compatibility. The installer builder's explicit legacy credential-embedding API remains for controlled private deployments; never use that path for a publicly distributed artifact. CI may still require its separate repository-read credentials to ingest logs; those belong to CI, not endpoints.

Any shared token already embedded in a previously distributed installer must be revoked and replaced on GitHub. Updating this source cannot remove credentials from existing downloaded executables. Private log repositories and enrollment are still necessary even when signed telemetry verification is enabled.

## Use the installed runtime

On macOS, call the installed app binary’s existing module entry, so enrollment
targets that automation’s actual profile without a separate Python installation:

```sh
"$HOME/Applications/AutoStation/automation-health-check.app/Contents/MacOS/automation-health-check" --module wrapper_core logging-enroll --repo TEAM/PRIVATE-LOGS --from-gh
"$HOME/Applications/AutoStation/automation-health-check.app/Contents/MacOS/automation-health-check" --module wrapper_core telemetry-enroll --device-id YOUR-DEVICE --automation automation-health-check --ring dev
```

Use a lowercase device ID (letters, digits and hyphens). Replace the automation
name with your installed app. On Windows, use the bundled Python launcher with
`-m wrapper_core` and the installed profile’s wrapper on its module path, as used
by its scheduled tasks. Source-checkout enrollment is a different profile unless
you deliberately select the installed `--home`. Never enroll by executing an
unreviewed app or handing credentials to the public Pages site.
