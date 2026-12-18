# Runtime health check

A read-only Python automation for validating Windows/macOS installation, item
telemetry and scheduling through the existing wrapper lifecycle. It reports the
operating system and a successful item, without an LLM or external application.

Both platforms are declared. Use the existing NSIS builder on Windows and
`components/automation-builder/scripts/build_macos_installer.py` on macOS.
Source tests do not qualify signed native installers: record native release
acceptance before enabling a production download.
