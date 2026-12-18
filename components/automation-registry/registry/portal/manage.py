"""Reviewed authoring requests inside the existing Pages admin/theme.

No browser credentials or second control plane: prepare inputs for the existing
provider-authenticated ops-action workflow. The CI job applies real validation and
opens the actual PR/MR diff before release approval.
"""
from .common import esc, json_for_script
from .admin import github_config


def panel(manifest, config):
    cfg = github_config(config)
    data = {'config': {k: cfg.get(k, '') for k in ('platform', 'github_repo', 'ops_workflow', 'ops_ref',
               'gitlab_url', 'project_path', 'default_branch')},
            'automations': sorted((manifest.get('automations') or {}).keys()),
            'pipelines': manifest.get('pipelines') or {},
            'operator_access': manifest.get('operator_access')}
    return '''<details class="more" id="manage-automation"><summary>Create, configure, and chain automations</summary>
<div class="ibody panel" id="managed-changes">
<p>Use the existing registry and release pipelines. Manifest changes open a reviewed pull request or merge request; the browser stores no provider token. No change is deployed by this form.</p>
<div class="field"><label for="managed-action">Change</label><select id="managed-action">
<option value="new-automation">Register an automation</option><option value="edit-automation">Edit metadata or schedule</option>
<option value="upsert-pipeline">Create or edit an event-chain pipeline</option><option value="delete-pipeline">Remove an event-chain pipeline</option>
<option value="pipeline-run">Run a named pipeline</option><option value="cancel-run">Cancel an exact active run</option></select></div>
<div class="field"><label for="managed-target">Automation or pipeline name</label><input id="managed-target" maxlength="63" autocomplete="off"></div>
<div class="field"><label for="managed-reason">Reason for the change</label><input id="managed-reason" maxlength="300" autocomplete="off" required></div>
<div class="field"><label for="managed-params">Configuration (JSON; no secrets)</label><textarea id="managed-params" rows="12" spellcheck="false"></textarea></div>
<p id="managed-help" class="sub"></p><button class="btn primary" id="managed-prepare" type="button">Prepare reviewed request</button>
<div id="managed-result" role="status" aria-live="polite"></div>
<p>Permissions are your GitHub repository/team permissions, branch approval rules, and the optional reviewed <code>operator_access</code> action policy. Manage membership in the existing repository settings; Pages itself is not an identity service.</p>
<details><summary>Registered pipelines and access policy</summary><pre id="managed-policy"></pre></details>
</div></details><script type="application/json" id="managed-data">''' + json_for_script(data) + '</script>'


SCRIPT = r'''
(function () {
  'use strict';
  var root = document.getElementById('managed-changes'), source = document.getElementById('managed-data');
  if (!root || !source) return;
  var data = JSON.parse(source.textContent), cfg = data.config;
  function el(name) { return document.getElementById('managed-' + name); }
  function text(tag, value) { var node = document.createElement(tag); node.textContent = value; return node; }
  function quote(value) { return "'" + String(value).replace(/[\x00-\x1f\x7f]/g, ' ').replace(/'/g, "'\\''") + "'"; }
  var examples = {
    'new-automation': {owner:'team@example.com',description:'Describe the process',owner_team:'Your team',classification:'internal'},
    'edit-automation': {description:'Updated purpose',schedule:{timezone:'UTC',slots:[{id:'poll',type:'poll',every_minutes:5,params:{}}]}},
    'upsert-pipeline': {description:'Explain the chain',owner:'team@example.com',model:'event-chain',enabled:false,steps:[
      {automation:'automation-first',ring:'dev',slot:'poll',params:{},on_status:'success'},
      {automation:'automation-second',ring:'dev',slot:'poll',params:{},on_status:'success'}]},
    'delete-pipeline': {}, 'pipeline-run': {}, 'cancel-run': {run_id:'COPY-EXACT-RUN-ID'}
  };
  var help = {
    'new-automation':'Registration creates a paused registry entry. Publish the tested payload through the existing automation project workflow before promoting or resuming it.',
    'edit-automation':'Edit descriptive metadata, ownership, catalog fields, supported platforms or the schedule. Artifact versions and deployment rings use the existing release controls.',
    'upsert-pipeline':'Event chains have 2–4 distinct automations in one ring, all using poll slots. Each source step advances on its on_status outcome. They use existing signed triggers, polling and advisory telemetry; they are not a durable transaction engine. Enable only after review.',
    'delete-pipeline':'Removal stops future advancement. It does not undo completed actions or terminate an already running payload.',
    'cancel-run':'Requests exact-run termination through a reviewed manifest change. Requires pinned registry keys and a connected updated runtime; publication latency applies and external effects cannot be undone.',
    'pipeline-run':'Queues the first step of an enabled, reviewed pipeline through the protected triggers branch. Later steps retain lineage and the exact pipeline definition digest.'
  };
  function choose() { el('params').value = JSON.stringify(examples[el('action').value], null, 2); el('help').textContent = help[el('action').value]; el('result').replaceChildren(); }
  el('action').addEventListener('change', choose); choose();
  el('policy').textContent = JSON.stringify({pipelines:data.pipelines,operator_access:data.operator_access || 'Not configured: existing provider permissions apply'}, null, 2);
  el('prepare').addEventListener('click', function () {
    var output = el('result'); output.replaceChildren();
    try {
      var action = el('action').value, target = el('target').value.trim(), reason = el('reason').value.trim(), params = JSON.parse(el('params').value);
      if (!/^[a-z0-9][a-z0-9-]{1,62}$/.test(target)) throw new Error('Use a lowercase name containing letters, digits and dashes.');
      if (!reason || reason.length > 300 || /[\r\n]/.test(reason)) throw new Error('Give a single-line reason (up to 300 characters).');
      if (!params || Array.isArray(params) || typeof params !== 'object') throw new Error('Configuration must be a JSON object.');
      var encoded = JSON.stringify(params); if (encoded.length > 4000) throw new Error('Configuration exceeds the existing pipeline input limit (4000 characters).');
      var values = {ACTION:action,TARGET:target,REASON:reason,PARAMS:encoded};
      output.append(text('h3', 'Review the request in the existing GitHub/GitLab workflow'), text('pre', JSON.stringify(values, null, 2)));
      var link = text('a', cfg.platform === 'github' ? 'Open existing GitHub workflow' : 'Open prefilled GitLab pipeline');
      link.className = 'btn primary'; link.rel = 'noopener';
      if (cfg.platform === 'github') {
        var base = 'https://github.com/' + cfg.github_repo;
        link.href = base + '/actions/workflows/' + encodeURIComponent(cfg.ops_workflow || 'ops-action.yml');
        output.append(text('p', 'GitHub authenticates and authorizes the request. Choose Run workflow and use the inputs above, or run this bash command with your authenticated GitHub CLI:'));
        var command = 'gh workflow run ' + quote(cfg.ops_workflow || 'ops-action.yml') + ' --repo ' + quote(cfg.github_repo) + ' --ref ' + quote(cfg.ops_ref || 'main');
        Object.keys(values).forEach(function (key) { command += ' -f ' + key.toLowerCase() + '=' + quote(values[key]); });
        output.append(text('pre', command));
      } else {
        var base = cfg.gitlab_url.replace(/\/$/, '') + '/' + cfg.project_path.replace(/^\/|\/$/g, '');
        link.href = base + '/-/pipelines/new?ref=' + encodeURIComponent(cfg.ops_ref || 'main') + Object.keys(values).map(function (key) { return '&var[' + encodeURIComponent(key) + ']=' + encodeURIComponent(values[key]); }).join('');
      }
      output.append(link, text('p', 'CI performs the authoritative validation. For configuration changes, review the generated PR/MR diff before approval. GitHub/GitLab approval rules remain in force.'));
    } catch (error) { output.append(text('p', error.message)); }
  });
}());
'''
