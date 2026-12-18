# Pause and cancel running work

Pause/resume retains its meaning: control future runs through the reviewed registry.
Pausing alone does not terminate a currently executing payload.

Cancellation targets one exact run ID. It stops the local payload process tree and
prevents retry/remediation from starting it again. It cannot undo completed external
actions; inspect target effects before deliberately retrying uncertain work.

## Local stop

Use the installing user's runtime/profile and its current run ID:

```sh
python -m wrapper_core cancel automation-example --run-id EXACT-RUN-ID --reason "Operator requested stop"
```

Set `AUTOMAGIX_HOME` to the correct profile if necessary. Windows installed Python
is under `%LOCALAPPDATA%\AUTOMAGIX\python\python.exe`. On Mac, use existing dispatch:

```sh
"$HOME/Applications/AutoStation/automation-example.app/Contents/MacOS/automation-example" --module wrapper_core cancel automation-example --run-id EXACT-RUN-ID --reason "Operator requested stop"
```

This writes an owner-only request. It never accepts arbitrary PIDs and will not stop
a later run with a different ID. Requests expire within one hour. Payload waits and
retry backoff check local requests regularly; network/OS termination can add delay.
The current OS user remains the local control boundary.

## Reviewed remote request

In Fleet → Admin actions → Create, configure, and chain automations, choose **Cancel
an exact active run**. Provide the automation/reason and `{"run_id":"EXACT-RUN-ID"}`.
The existing ops-action workflow checks provider/operator permission and opens the
manifest PR/MR. Review, merge and publish through the current Pages pipeline.
`cancel-run` is an explicit operator_access action; pause permission alone does not
grant it. Reasons/workflow inputs must not contain secrets.

Remote cancellation requires the updated runtime with pinned registry public keys.
These are distinct from Apple/Windows publisher-signing certificates. An unsigned
registry never authorizes process termination. The wrapper checks signed manifests
at a bounded interval, rejects untrusted/replayed data, and matches its automation
and run ID within the request lifetime. It applies no software updates mid-run.

Review, Pages publication, outages, sleeping/logged-out endpoints and polling mean
this is **not an instantaneous emergency-stop channel**. If a request expires before
publication, create a fresh reviewed request. Use the machine's approved OS/operator
controls for urgent local containment.

Telemetry records `cancelled`, exit code3 and OperatorCancelled. It is not counted
as a completed business run and never advances event-chain pipelines. Operators
must reconcile external effects before starting new work.

If termination cannot be confirmed, the runtime records CancellationUnconfirmed,
keeps a local `state/cancellation-holds/<automation>.json` hold and blocks later
runs. A hold also survives wrapper failure during termination. An OS operator must
verify containment and reconcile external effects before deliberately removing
that hold file. It never expires automatically and is not cleared by resume.
