# Native installer exercises

These local harnesses exercise the existing per-automation Windows `.exe` and macOS `.dmg`. They do not publish, change GitHub settings, or mark a candidate/product qualified. Start with the portable `automation-health-check`, never the certification/login automation.

Default mode is read-only preflight. Actual installation, scheduler registration, application execution and uninstall require **both** the installation opt-in and a disposable-environment assertion with environment/snapshot identifiers. Use a throwaway VM/user; an assertion is evidence of the operator's statement, not technical proof that a machine is pristine. Existing AutoStation product paths or jobs cause preflight failure. The harness refuses root/elevated execution.

Signing identities are not needed for an internal exercise. Pass `--allow-unsigned` / `-AllowUnsigned` explicitly to proceed with an unsigned candidate: native signature rejection remains a `blocked` check with the actual verdict, command and exit code. It never becomes a successful signature check or verified release.

macOS (Python 3.9+ is a harness prerequisite, not a product runtime requirement):

```sh
python3 tools/qualification/macOS_installer.py --artifact /path/automation-health-check.dmg --version 0.1.0 --report /tmp/mac-native-report.json
# Opt-in only when already inside the disposable environment:
python3 tools/qualification/macOS_installer.py --artifact /path/automation-health-check.dmg --version 0.1.0 --report /tmp/mac-native-report.json --allow-install --allow-unsigned --disposable-environment --environment-id disposable-mac-vm --clean-snapshot-id baseline
```

Windows, standard-user PowerShell:

```powershell
.\tools\qualification\Windows_installer.ps1 -Installer C:\Candidates\automation-health-check-setup.exe -Version 0.1.0 -Report C:\Evidence\windows-native-report.json
# Add only on the disposable machine:
# -AllowInstall -AllowUnsigned -DisposableEnvironment -EnvironmentId disposable-win-vm -CleanSnapshotId baseline
```

Optional upgrade and second-app candidates enable their respective exercises. The second automation must be a separately built portable health-check automation, such as `automation-health-check-isolation`. Supply actual distinct candidates; omitted exercises remain blocked. The Mac harness verifies codesign/Gatekeeper/stapler, mounts the artifact read-only, invokes the native install-only entry, verifies the actual launchd service, executes the installed lifecycle locally and checks `healthy=True` run evidence. Windows verifies Authenticode, uses `/S /NORUN`, verifies actual scheduled-task registration and executes the installed bundled Python lifecycle. These registration checks do **not** establish clock-triggered scheduling across reboot/sleep or OS privacy-prompt behavior; those remain separate acceptance exercises.

A separate `--test-native-credentials` / `-TestNativeCredentials` opt-in performs a generated secret's store/read/delete under a temporary UUID namespace. The value stays in child memory, is never passed on the command line or printed, and deletion runs in `finally`. Do not enable this against a real user's working vault. Native credential tests here are tested with mocks only until an operator runs the harness on a disposable host.

Reports use `schema_version:1`, optional candidate ID, automation/version, OS/architecture, artifact SHA-256, environment attestations and granular `checks` with `pass|fail|blocked`, details and command/exit evidence. `qualified` is always false. Attach the report to the qualification ledger as evidence for specific observed acceptance outcomes; it cannot satisfy all acceptance items automatically. Raw business data and credentials do not belong in the report.

Cleanup is attempted in `finally`; failed cleanup stays a failure in the report. Retain the disposable VM until failures are investigated, then revert its snapshot. No current host has been certified clean, and neither harness has been executed against native installers as part of authoring these scripts.
