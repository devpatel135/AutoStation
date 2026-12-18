"""Authoring surface inside the existing Fleet tab; uses the existing Studio chain.

The published static site remains useful without a backend. Source generation is
an explicit local-companion feature, while publication stays in the existing
GitHub reviewed pipelines.
"""


def authoring_body() -> str:
    return '''<details class="more" id="create-automation"><summary>Create an automation</summary>
<div class="ibody panel" id="studio-authoring">
<p>Design and scaffold a project with the existing AutoStation Studio. Run the desktop companion for local authoring; releases and permission checks remain in your GitHub projects.</p>
<p id="authoring-status" role="status" aria-live="polite">Checking local authoring availability…</p>
<details class="more"><summary>Create from a template (no LLM required)</summary><div class="ibody">
<form id="authoring-template"><div class="field"><label for="authoring-template-name">Automation name</label><input id="authoring-template-name" value="automation-my-process" required></div>
<div class="field"><label for="authoring-template-owner">Owning team email</label><input id="authoring-template-owner" type="email" required></div>
<div class="field"><label for="authoring-template-runtime">Template</label><select id="authoring-template-runtime"><option value="python">Python</option><option value="transactional">Transactional Python</option><option value="node">Node / browser</option></select></div>
<div class="field"><label for="authoring-template-description">Description</label><input id="authoring-template-description" maxlength="2000" required></div>
<button class="btn primary" id="authoring-template-create" type="submit" disabled>Create project</button>
</form></div></details>
<p class="sub">Node projects require a reviewed native Node/framework bundle and a supported browser on the execution machine.</p><h3>Design with assistance</h3>
<form id="authoring-goal"><div class="field"><label for="authoring-description">What should the automation do?</label><textarea id="authoring-description" rows="4" maxlength="12000" required></textarea></div>
<button class="btn primary" id="authoring-start" type="submit" disabled>Start design</button></form>
<div id="authoring-session" hidden><p id="authoring-progress"></p>
<div class="field"><label for="authoring-clarification">Answer a question or add a clarification</label><textarea id="authoring-clarification" rows="2" maxlength="12000"></textarea></div>
<button class="btn" id="authoring-add" type="button">Add clarification</button>
<button class="btn primary" id="authoring-next" type="button">Run next design step</button>
<button class="btn" id="authoring-retry" type="button" hidden>Re-run previous step</button>
<pre id="authoring-output" tabindex="0"></pre>
<div id="authoring-scaffold" hidden><div class="field"><label for="authoring-outdir">Project folder under your home directory</label><input id="authoring-outdir" value="autostation-projects" autocomplete="off"></div>
<label><input type="checkbox" id="authoring-no-verify"> Skip generated-project tests (development only)</label>
<button class="btn primary" id="authoring-create" type="button">Create project files</button>
<p>Review the generated business logic, test it against the real target, then publish using your existing automation project pipeline. Scaffolding creates a starting point, not a production-approved release.</p></div></div>
<details class="more" id="local-project-editor"><summary>Import, edit and export a local project</summary><div class="ibody">
<p>Only registered projects under <code>~/autostation-projects</code> are editable here. Import a source ZIP containing <code>automation.yaml</code> at its root. Import never runs code or installs dependencies. Changes stay local until you submit them through your existing GitHub review workflow.</p>
<div class="field"><label for="authoring-import-file">Python/Node source ZIP (up to 700 KB compressed)</label><input id="authoring-import-file" type="file" accept=".zip,application/zip"></div>
<label for="authoring-import-digest">Reviewed draft ZIP SHA-256 (optional for first import; required to verify a team handoff)</label><input id="authoring-import-digest" autocomplete="off" maxlength="64">
<button class="btn" id="authoring-import" type="button" disabled>Import source ZIP</button>
<button class="btn" id="authoring-project-refresh" type="button" disabled>Refresh local projects</button>
<div class="field"><label for="authoring-project">Registered local project</label><select id="authoring-project"><option value="">Choose a project</option></select></div>
<div class="field"><label for="authoring-project-file">Source or text asset</label><select id="authoring-project-file"></select></div>
<div class="field"><label for="authoring-project-source">File contents (source only; not executed)</label><textarea id="authoring-project-source" rows="18" spellcheck="false"></textarea></div>
<p class="sub" id="authoring-project-revision">Load a registered project before editing.</p>
<button class="btn primary" id="authoring-project-save" type="button" disabled>Save local file</button>
<button class="btn" id="authoring-project-export" type="button" disabled>Export reviewed source ZIP</button>
<details class="more"><summary>Record and test reviewed source locally</summary><div class="ibody">
<p>Recorder opens a new disposable browser profile. Sign in yourself; existing browser sessions and native credentials are not imported. Typed values and URL paths/queries are omitted from the generated draft. Review selectors and configure placeholders before testing.</p>
<label for="authoring-record-name">New automation name</label><input id="authoring-record-name" value="automation-recorded" autocomplete="off">
<label for="authoring-record-url">HTTPS start URL (no credentials, query or fragment)</label><input id="authoring-record-url" type="url" autocomplete="off">
<label for="authoring-record-channel">Installed browser</label><select id="authoring-record-channel"><option value="msedge">Microsoft Edge</option><option value="chrome">Google Chrome</option><option value="chromium">Playwright Chromium</option></select>
<label><input id="authoring-record-confirm" type="checkbox">Open the browser and record my actions for up to 10 minutes. I will review generated source before sharing.</label>
<button class="btn" id="authoring-record-start" type="button" disabled>Start browser recorder</button>
<p>Run uses the existing wrapper lifecycle in a disposable test profile. This executes reviewed source with your OS account permissions; it is not an OS sandbox. No dependency installation or installed-profile credential enrollment occurs. Dry-run behavior depends on the source honoring dry-run guards.</p>
<label for="authoring-execute-mode">Lifecycle mode</label><select id="authoring-execute-mode"><option value="dry-run">Dry-run</option><option value="run">Run (may change target systems)</option></select>
<label for="authoring-execute-timeout">Maximum payload duration (1–120 seconds)</label><input id="authoring-execute-timeout" type="number" min="1" max="120" value="60">
<label><input id="authoring-execute-confirm" type="checkbox">I reviewed and trust all source and dependencies, and authorize this local execution and any target-system effects.</label>
<button class="btn" id="authoring-execute-start" type="button" disabled>Run reviewed local lifecycle</button>
<button class="btn" id="authoring-job-refresh" type="button" disabled>Refresh job outcome</button>
<button class="btn" id="authoring-job-cancel" type="button" disabled>Stop local job</button>
<pre id="authoring-job-output" tabindex="0"></pre>
<p class="sub">Only one authoring job runs at a time. Stop cannot undo external changes. Raw output, arbitrary results and temporary browser profiles are discarded; only safe status and counts are shown. Job summaries last for this companion session.</p>
<label for="authoring-dependencies">Reviewed dependency declarations (exact versions; metadata only)</label><textarea id="authoring-dependencies" rows="5" spellcheck="false">{"schema_version":1,"python":{},"node":{}}</textarea>
<button class="btn" id="authoring-dependencies-save" type="button" disabled>Save declarations without installing</button>
<label for="authoring-project-assets">Passive data assets</label><pre id="authoring-project-assets" tabindex="0"></pre>
<p class="sub">ZIP imports support existing text assets and bounded static 8-bit PNG files beneath assets/. PNG metadata/animation and executable archives are refused. Asset size/digest manifest is included in deterministic exports. Optional autostation.dependencies.json declares exact Python/Node versions for manual review only; nothing is installed automatically. Transfer an exported ZIP plus its SHA-256 through your existing reviewed repository for immutable team drafts; import creates a new local project and never overwrites an existing draft. This is not simultaneous editing.</p>
</div></details>
<details class="more"><summary>Connections and non-secret defaults</summary><div class="ibody">
<p>Credentials stay in the current OS account's native vault. Exported source contains references only. Source setup does not enroll an installed automation's runtime profile.</p>
<label for="authoring-connection-alias">Connection alias</label><input id="authoring-connection-alias" autocomplete="off">
<label for="authoring-connection-kind">Format</label><select id="authoring-connection-kind"><option value="raw">Raw credential</option><option value="username-password">Username/password</option></select>
<label for="authoring-connection-value">Raw credential</label><input id="authoring-connection-value" type="password" autocomplete="new-password">
<label for="authoring-connection-user">Username (pair format only)</label><input id="authoring-connection-user" autocomplete="off">
<label for="authoring-connection-password">Password (pair format only)</label><input id="authoring-connection-password" type="password" autocomplete="new-password">
<button class="btn" id="authoring-connection-save" type="button" disabled>Store or rotate native credential</button>
<label for="authoring-connections">Reference readiness</label><select id="authoring-connections"></select>
<button class="btn" id="authoring-connection-delete" type="button" disabled>Delete selected credential</button>
<button class="btn" id="authoring-connection-enroll" type="button" disabled>Prepare installed-profile enrollment</button>
<button class="btn" id="authoring-settings-refresh" type="button" disabled>Refresh readiness</button>
<pre id="authoring-connection-usage" tabindex="0"></pre>
<label for="authoring-parameters">Non-secret defaults (JSON)</label><textarea id="authoring-parameters" rows="5" spellcheck="false">{}</textarea>
<button class="btn" id="authoring-parameters-save" type="button" disabled>Save defaults</button>
<p class="sub">Python uses <code>wrapper_core.activities.project_settings.load(Path(__file__).parent)</code>: <code>.param()</code> respects run overrides, while <code>.raw()</code> and <code>.credential()</code> resolve native references. Setup does not contact target services.</p>
</div></details>
<details class="more"><summary>Prepare existing GitHub source review</summary><div class="ibody">
<p>Commands only: nothing is copied, committed, pushed or sent. Review the diff and run tests before manually running the desired commands.</p>
<label for="authoring-handoff-repository">GitHub owner/repository</label><input id="authoring-handoff-repository" autocomplete="off">
<label for="authoring-handoff-checkout">Existing checkout beneath home</label><input id="authoring-handoff-checkout" autocomplete="off">
<label for="authoring-handoff-branch">New codex/ branch</label><input id="authoring-handoff-branch" autocomplete="off">
<button class="btn" id="authoring-handoff-prepare" type="button" disabled>Prepare manual draft PR commands</button>
<pre id="authoring-handoff-output" tabindex="0"></pre></div></details>
<p class="sub">Exports omit local caches, Git metadata and dependency folders; known secret files, private keys and dependency install hooks are refused. Review all source for confidential data before sharing. Only the documented passive data formats are supported; arbitrary executable archives are refused.</p>
</div></details>
<p class="sub">Your LLM endpoint must be configured for the design chain. API-based scaffolding and recorder commands remain available from <a href="#/docs/GETTING_STARTED">Getting started</a>.</p>
</div></details>'''
