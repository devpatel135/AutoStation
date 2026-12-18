"""Reviewed authoring requests inside the existing Pages admin/theme.

No browser credentials or second control plane: prepare inputs for the existing
provider-authenticated ops-action workflow. The CI job applies real validation and
opens the actual PR/MR diff before release approval.
"""
from .common import esc, json_for_script
from .admin import github_config


def panel(manifest, config, pipeline_runs=None):
    cfg = github_config(config)
    data = {'config': {k: cfg.get(k, '') for k in ('platform', 'github_repo', 'ops_workflow', 'ops_ref',
               'gitlab_url', 'project_path', 'default_branch')},
            'automations': sorted((manifest.get('automations') or {}).keys()),
            'pipelines': manifest.get('pipelines') or {},
            'operator_access': manifest.get('operator_access'),
            'pipeline_runs': {key:{field:value for field,value in state.items()
                 if field in {'pipeline','digest','status','step','next_step','created_at','updated_at','steps'}}
                 for key,state in (pipeline_runs or {}).items() if isinstance(state,dict)}}
    return '''<details class="more" id="manage-automation"><summary>Create, configure, and chain automations</summary>
<div class="ibody panel" id="managed-changes">
<p>Use the existing registry and release pipelines. Manifest changes open a reviewed pull request or merge request; the browser stores no provider token. No change is deployed by this form.</p>
<div class="field"><label for="managed-action">Change</label><select id="managed-action">
<option value="new-automation">Register an automation</option><option value="edit-automation">Edit metadata or schedule</option>
<option value="upsert-pipeline">Create or edit an event-chain pipeline</option><option value="delete-pipeline">Remove an event-chain pipeline</option>
<option value="pipeline-run">Run a named pipeline</option><option value="pipeline-approve">Approve an exact waiting pipeline step</option><option value="pipeline-reject">Reject an exact waiting pipeline step</option><option value="device-enroll">Enroll a telemetry device key</option><option value="device-revoke">Revoke a telemetry device key</option><option value="cancel-run">Cancel an exact active run</option></select></div>
<div class="field"><label for="managed-target">Automation or pipeline name</label><input id="managed-target" maxlength="63" autocomplete="off"></div>
<div class="field"><label for="managed-reason">Reason for the change</label><input id="managed-reason" maxlength="300" autocomplete="off" required></div>
<div class="field"><label for="managed-params">Configuration (JSON; no secrets)</label><textarea id="managed-params" rows="12" spellcheck="false"></textarea></div>
<p id="managed-help" class="sub"></p><button class="btn primary" id="managed-prepare" type="button">Prepare reviewed request</button>
<div id="managed-result" role="status" aria-live="polite"></div>
<p>Permissions are your GitHub repository/team permissions, branch approval rules, and the optional reviewed <code>operator_access</code> action policy. Manage membership in the existing repository settings; Pages itself is not an identity service.</p>
<details open><summary>Pipeline checkpoints and waiting approvals</summary><p>Review source evidence in private logs or the local companion before approving. These controls prepare an exact reviewed request.</p><div id="managed-runs"></div></details>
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
    'pipeline-approve': {pipeline_run:'COPY-EXACT-32-HEX-RUN',step:1,digest:'COPY-EXACT-64-HEX-DIGEST'},
    'pipeline-reject': {pipeline_run:'COPY-EXACT-32-HEX-RUN',step:1,digest:'COPY-EXACT-64-HEX-DIGEST'},
    'device-enroll': {public_key:'COPY-64-HEX-PUBLIC-KEY',host:'COPY-sha256-HOST-HASH-FROM-PROPOSAL',automations:['automation-first'],rings:['dev']},
    'device-revoke': {},
    'delete-pipeline': {}, 'pipeline-run': {}, 'cancel-run': {run_id:'COPY-EXACT-RUN-ID'}
  };
  var help = {
    'new-automation':'Registration creates a paused registry entry. Publish the tested payload through the existing automation project workflow before promoting or resuming it.',
    'edit-automation':'Edit descriptive metadata, ownership, catalog fields, supported platforms or the schedule. Artifact versions and deployment rings use the existing release controls.',
    'upsert-pipeline':'Event chains have 2–4 distinct automations in one ring, all using poll slots. Each source step advances on its on_status outcome. Optional successor fields: when:{path:["approved"],op:"eq",value:true}, map_params:{record_id:["id"]}, approval_required:true. Mapping requires output_classification:"public"; secret/URL paths are refused. require_authenticated_runs:true requires current enrolled-device signatures. Protected run/step checkpoints do not make external effects transactional. Enable only after review.',
    'device-enroll':'Enroll only the public key and exact approved host hash/automation/ring scope from the local proposal. Requires enforced operator_access; never paste a private device key.',
    'device-revoke':'Revokes future signature acceptance after reviewed merge. Historical signatures remain cryptographically intact but are no longer current authorized identity.',
    'pipeline-approve':'Approves only a protected checkpoint waiting on this exact run, step and release digest. Requires explicit operator_access and trusted provider CI identity. Effective only after reviewed PR/MR merge.',
    'pipeline-reject':'Rejects the exact waiting gate through the same reviewed provider workflow; no later step is queued.',
    'delete-pipeline':'Removal stops future advancement. It does not undo completed actions or terminate an already running payload.',
    'cancel-run':'Requests exact-run termination through a reviewed manifest change. Requires pinned registry keys and a connected updated runtime; publication latency applies and external effects cannot be undone.',
    'pipeline-run':'Queues the first step of an enabled, reviewed pipeline through the protected triggers branch. Later steps retain lineage and the exact pipeline definition digest.'
  };
  function choose() { el('params').value = JSON.stringify(examples[el('action').value], null, 2); el('help').textContent = help[el('action').value]; el('result').replaceChildren(); }
  el('action').addEventListener('change', choose); choose();
  function renderRuns() {
    var output = el('runs'), entries = Object.entries(data.pipeline_runs || {}).slice(-100);
    if (!entries.length) { output.append(text('p', 'No pipeline run checkpoints yet.')); return; }
    var table = document.createElement('table'), head = document.createElement('tr');
    ['Pipeline / run', 'Status / step', 'Release digest', 'Review'].forEach(function (label) { head.append(text('th', label)); });
    table.append(head);
    entries.forEach(function (entry) {
      var id = entry[0], state = entry[1], row = document.createElement('tr'), actions = document.createElement('td');
      row.append(text('td', state.pipeline + ' / ' + id), text('td', state.status + ' / ' + String(state.next_step == null ? state.step : state.next_step)), text('td', state.digest));
      if (state.status === 'waiting_approval') ['approve', 'reject'].forEach(function (decision) {
        var button = text('button', 'Prepare ' + decision); button.type = 'button'; button.className = 'btn';
        button.addEventListener('click', function () {
          el('action').value = 'pipeline-' + decision; choose(); el('target').value = state.pipeline;
          el('params').value = JSON.stringify({pipeline_run:id,step:state.next_step,digest:state.digest}, null, 2);
          el('reason').focus();
        }); actions.append(button);
      });
      row.append(actions); table.append(row);
    }); output.append(table);
  }
  renderRuns();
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
