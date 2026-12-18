# Optional authenticated device telemetry

Device signatures run over the existing GitHub/GitLab/dir transports. They authenticate origin and scope without a hosted ingestion service. They do not make a shared upload token write-only, hide data from a read-capable token, prove business outcomes, or sandbox code under the worker account.

## Explicit local enrollment

Use the installed Python/runtime under the actual execution account:

```sh
python -m wrapper_core telemetry-enroll --home /actual/runtime/home --device-id device-random-identifier --automation automation-health-check --ring pilot
```

On a packaged Mac app, use its existing dispatch: `/path/automation-name.app/Contents/MacOS/automation-name --module wrapper_core telemetry-enroll --device-id device-random-identifier --automation automation-name --ring pilot`. The app sets its own runtime home.

Only this explicit command generates a device seed. It stores the private seed in native Credential Manager/Keychain and public metadata in `config/telemetry-device.json`. It refuses insecure development secret mode and accidental replacement. Output is a public enrollment proposal, never the seed. Normal sends/installers do not generate keys. Keep device IDs opaque rather than embedding confidential names.

A reviewed registry change enrolls exactly:

```yaml
telemetry:
  devices:
    device-random-identifier:
      public_key: "<64 lowercase hex characters from the enrollment proposal>"
      status: active
      host: "sha256-<SHA-256 of the exact reported host name>"
      automations: [automation-health-check]
      rings: [pilot]
```

The new CLI proposes hashed host bindings to avoid putting raw hostnames in the registry. A hash of a guessable hostname is pseudonymous, not encryption. Existing plaintext exact-host bindings remain compatible but disclose their value in source/registry publication.

Revoke through a reviewed `status: revoked` change. Verifiers consult the **current** registry even for archived records; replacing the public key invalidates old signatures. The native key is user/profile-bound and never included in backup. Recovered profiles require explicit local re-enrollment and a reviewed registry update. Use `python -m wrapper_core telemetry-enroll --home /runtime --device-id device-random-identifier --forget-local` to remove the local key/metadata explicitly; final automation uninstall also removes it. Failed native deletion retains metadata for recovery. Deleting a local key does not revoke a compromised copy; use a new identity and revoke the old entry. Mac programmatic enrollment requires the matching `AUTOMAGIX_HOME`; CLI `--home` sets it explicitly.

## Runtime and ingestion

`transport.emit` signs final run, heartbeat, lifecycle and evidence records when an identity was explicitly enrolled. Node payloads use the same Python wrapper lifecycle; no device key is placed in their environment. Missing/denied configured keys cause spooling, never an unsigned downgrade. Signed retries keep the original nonce/signature.

The domain-separated canonical document binds payload, device/key, host, automation, ring, kind, artifact path/ID, issued time and nonce. Known timestamp representations are normalized to UTC before signing/verifying. Derived `_trust` and `_path` fields never authorize anything. Future signatures and signatures older than 90 days are refused.

```sh
python -m automation_logging ingest --source dir --from /private/logs-checkout --out /private/archive --manifest /reviewed/manifest.yaml --replay-state /protected-ci-state/telemetry-replay.sqlite
```

Both new flags also work with the existing Git-ref source. Current enrollment, signature, host/ring/automation scope and transport-path bindings are verified. Tampered/revoked/out-of-scope signed records are rejected. Uploader trust flags are stripped. Unsigned legacy records remain **advisory**. Signed records ingested without a reviewed manifest also remain advisory. A valid authenticated upload may replace an advisory path collision; another authenticated identity/content may not overwrite it.

The signed envelope remains in the archive. Authenticated pipeline/approval decisions must call `verify_run(record, current_manifest)` again rather than trusting archived flags. A shared upload token cannot forge another device's signature, but compromised payloads running as the device's OS account can access its vault. Separate trust domains require separate worker accounts.

## Persistent replay receipts

Receipts contain only SHA-256 hashes of device, nonce, artifact identity and canonical content—no raw events, hostnames, users or business fields. Changed reuse of a nonce/artifact is rejected. Identical signed data can idempotently rebuild a fresh CI archive, preserving historical records.

Persist this SQLite file through a **protected CI-only** state/cache channel. A fresh file every build loses cross-build history. A receipt DB supplied by an endpoint-writable branch is not authoritative. Hash-only data is safe from raw-data disclosure, but integrity still matters. Existing protected pipeline/approval ledgers remain responsible for decision/effect deduplication. This is not exactly-once external execution.

Keep raw archives, signed envelopes, rejected payloads and receipt state outside public Pages. Device authentication does not make Pages private or authorize detailed publication; the separate reviewed publishing policy must produce the sanitized projection.

Tests use real Ed25519 signatures, mocked native vaults and temporary files/SQLite databases. No real vault enrollment or production upload was performed. Native enrollment/rotation and cross-machine acceptance remain qualification work.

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
