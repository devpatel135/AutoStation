/* Existing Pages shell, existing Studio API, existing GitHub release workflow. */
(function () {
  'use strict';
  AS.hook('fleet', function () {
    var host = document.getElementById('studio-authoring');
    if (!host) return;
    function el(id) { return document.getElementById('authoring-' + id); }
    var session = null, current = 0, busy = false;
    var steps = ['goal_refinement', 'item_model', 'error_classes', 'llm_integration', 'schedule_output', 'contract'];
    function status(text, error) { if (!host.isConnected) return; el('status').textContent = text; el('status').setAttribute('role', error ? 'alert' : 'status'); }
    function lock(on) { busy = on; ['start', 'add', 'next', 'retry', 'create', 'template-create', 'import', 'project-refresh', 'project-save', 'project-export', 'connection-save', 'connection-delete', 'connection-enroll', 'settings-refresh', 'parameters-save', 'handoff-prepare', 'record-start', 'dependencies-save', 'execute-start', 'job-refresh', 'job-cancel'].forEach(function (key) { el(key).disabled = on; }); }
    function api(path, body, method) {
      return fetch(path, {method: method || (body === undefined ? 'GET' : 'POST'), credentials: 'same-origin',
        headers: {'Content-Type': 'application/json', 'X-AutoStation-Local': '1'}, body: body === undefined ? undefined : JSON.stringify(body)})
        .then(function (r) { return r.json().then(function (data) { if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail || data)); return data; }); });
    }
    function operation(fn) { if (busy) return; lock(true); Promise.resolve().then(fn).catch(function (e) { status(e.message, true); }).finally(function () { if (host.isConnected) lock(false); }); }
    api('/health').then(function (data) {
      if (!data || data.version !== '0.1.0') throw new Error('Local Studio is not available');
      el('start').disabled = false; el('template-create').disabled = false; el('import').disabled = false; el('project-refresh').disabled = false; el('record-start').disabled = false; refreshProjects(); status('Local Studio connected. Start with the process you want to automate.');
    }).catch(function () { status('Local authoring is available in the desktop companion. The published site continues to use GitHub for releases and operations.'); });
    var project = null;
    function showProject(data) {
      project = data;
      var select = el('project-file'); select.replaceChildren();
      Object.keys(data.files).sort().forEach(function (name) { var option = document.createElement('option'); option.value = name; option.textContent = name; select.append(option); });
      el('project-source').value = data.files[select.value] || '';
      el('project-revision').textContent = 'Source digest: ' + data.digest + '. Saves reject concurrent changes; reload if another editor changed the project.';
      el('project-save').disabled = false; el('project-export').disabled = false; el('execute-start').disabled = false;
      el('dependencies-save').disabled = false;
      el('dependencies').value = data.files['autostation.dependencies.json'] || JSON.stringify({schema_version:1,python:{},node:{}}, null, 2);
      el('project-assets').textContent = JSON.stringify(data.assets || {}, null, 2);
      el('handoff-branch').value = 'codex/' + data.name.slice(0, 65) + '-review';
      refreshSettings(data.name);
    }
    function refreshProjects(selected) {
      return api('/api/local-projects').then(function (items) {
        var select = el('project'); select.replaceChildren();
        var empty = document.createElement('option'); empty.value = ''; empty.textContent = items.length ? 'Choose a project' : 'No registered local projects'; select.append(empty);
        items.forEach(function (item) { var option = document.createElement('option'); option.value = item.name; option.textContent = item.name + ' (' + item.runtime + ')'; select.append(option); });
        if (selected) select.value = selected;
      }).catch(function (error) { status(error.message, true); });
    }
    function requireSavedProject() {
      if (!project) throw new Error('Load a project first');
      if (project.files[el('project-file').value] !== el('project-source').value) throw new Error('Save source edits before changing settings or preparing handoff');
    }
    function refreshSettings(name) { return api('/api/local-projects/' + encodeURIComponent(name) + '/settings').then(function (data) {
      if (!project || project.name !== name) return;
      el('connections').replaceChildren();
      data.connections.forEach(function (profile) { var option = document.createElement('option'); option.value = profile.alias; option.textContent = profile.alias + ' · ' + profile.kind + ' · ' + profile.status; el('connections').append(option); });
      el('parameters').value = JSON.stringify(data.parameters, null, 2);
      el('connection-usage').textContent = data.scope_notice + '\nCurrent profile: ' + data.runtime_profile;
      ['connection-save','connection-delete','connection-enroll','settings-refresh','parameters-save','handoff-prepare'].forEach(function (id) { el(id).disabled = false; });
    }).catch(function (error) { status(error.message, true); }); }
    var activeJob = null;
    function showJob(data) {
      activeJob = data.id;
      el('job-output').textContent = JSON.stringify(data, null, 2);
      el('job-refresh').disabled = false; el('job-cancel').disabled = data.state !== 'running';
      if (data.kind === 'record' && data.state === 'succeeded') return refreshProjects(data.project).then(function () { return api('/api/local-projects/' + encodeURIComponent(data.project)).then(showProject); });
    }
    el('dependencies-save').addEventListener('click', function () { operation(function () { requireSavedProject(); var declaration;
      try { declaration = JSON.parse(el('dependencies').value); } catch (_) { throw new Error('Dependency declaration must be valid JSON'); }
      return api('/api/local-projects/' + encodeURIComponent(project.name) + '/dependencies', {digest:project.digest,declaration:declaration}, 'PUT').then(showProject).then(function () { status('Pinned dependency declarations saved for review. Nothing was installed.'); });
    }); });
    el('record-start').addEventListener('click', function () { operation(function () {
      if (!el('record-confirm').checked) throw new Error('Confirm opening a disposable recording browser first');
      el('record-confirm').checked = false;
      return api('/api/authoring/record', {confirmed:true,name:el('record-name').value,url:el('record-url').value,channel:el('record-channel').value,timeout_s:600}).then(showJob).then(function () { status('Recorder started. Interact in the new browser, then close it and refresh the job outcome.'); });
    }); });
    el('execute-start').addEventListener('click', function () { operation(function () {
      requireSavedProject();
      if (!el('execute-confirm').checked) throw new Error('Review and explicitly authorize local source execution first');
      el('execute-confirm').checked = false;
      return api('/api/local-projects/' + encodeURIComponent(project.name) + '/execute', {confirmed:true,digest:project.digest,mode:el('execute-mode').value,timeout_s:Number(el('execute-timeout').value)}).then(showJob).then(function () { status('Reviewed source submitted to the existing wrapper lifecycle. Refresh the outcome after completion.'); });
    }); });
    el('job-refresh').addEventListener('click', function () { operation(function () { if (!activeJob) throw new Error('Start a job first'); return api('/api/authoring/jobs/' + encodeURIComponent(activeJob)).then(showJob); }); });
    el('job-cancel').addEventListener('click', function () { operation(function () { if (!activeJob) throw new Error('Start a job first'); return api('/api/authoring/jobs/' + encodeURIComponent(activeJob) + '/cancel', {confirmed:true}).then(showJob).then(function () { status('Stop requested. Refresh until completion; review external effects before retrying.'); }); }); });
    function reloadProject() { return api('/api/local-projects/' + encodeURIComponent(project.name)).then(showProject); }
    el('settings-refresh').addEventListener('click', function () { operation(function () { requireSavedProject(); return reloadProject(); }); });
    el('parameters-save').addEventListener('click', function () { operation(function () { requireSavedProject(); var value;
      try { value = JSON.parse(el('parameters').value); } catch (_) { throw new Error('Parameters must be valid JSON'); }
      return api('/api/local-projects/' + encodeURIComponent(project.name) + '/parameters', {digest:project.digest,parameters:value}, 'PUT').then(reloadProject).then(function () { status('Non-secret defaults saved; the runtime helper applies defaults beneath schedule/run overrides.'); });
    }); });
    el('connection-save').addEventListener('click', function () { operation(function () { requireSavedProject(); var kind = el('connection-kind').value, alias = el('connection-alias').value, body = {kind:kind,digest:project.digest};
      if (kind === 'raw') body.value = el('connection-value').value;
      else { body.username = el('connection-user').value; body.password = el('connection-password').value; }
      el('connection-value').value = ''; el('connection-password').value = ''; el('connection-user').value = '';
      return api('/api/local-projects/' + encodeURIComponent(project.name) + '/connections/' + encodeURIComponent(alias), body, 'PUT').then(reloadProject).then(function () { status('Current-profile native storage confirmed. Installed runtimes need their own enrollment; no target service was tested.'); });
    }); });
    el('connection-delete').addEventListener('click', function () { operation(function () { requireSavedProject(); if (!el('connections').value) throw new Error('Choose a connection');
      return api('/api/local-projects/' + encodeURIComponent(project.name) + '/connections/' + encodeURIComponent(el('connections').value), {digest:project.digest}, 'DELETE').then(reloadProject).then(function () { status('Current-profile native deletion confirmed; reference removed.'); });
    }); });
    el('connection-enroll').addEventListener('click', function () { operation(function () { requireSavedProject(); if (!el('connections').value) throw new Error('Choose a connection');
      return api('/api/local-projects/' + encodeURIComponent(project.name) + '/connections/' + encodeURIComponent(el('connections').value) + '/enrollment', {digest:project.digest}).then(function (data) { el('connection-usage').textContent = data.notice + '\n\nmacOS:\n' + data.macos_bash + '\n\nWindows:\n' + data.windows_powershell; });
    }); });
    el('handoff-prepare').addEventListener('click', function () { operation(function () { requireSavedProject();
      return api('/api/local-projects/' + encodeURIComponent(project.name) + '/handoff', {repository:el('handoff-repository').value,checkout:el('handoff-checkout').value,branch:el('handoff-branch').value,digest:project.digest}).then(function (data) { el('handoff-output').textContent = data.notice + '\n\nBash:\n' + data.bash + '\n\nPowerShell:\n' + data.powershell; status('Manual commands prepared; nothing copied, committed, pushed or sent.'); });
    }); });
    el('project-refresh').addEventListener('click', function () { operation(function () { project = null; el('project-source').value = ''; el('project-file').replaceChildren(); return refreshProjects(); }); });
    el('project').addEventListener('change', function () { operation(function () {
      if (!el('project').value) { project = null; return; }
      return api('/api/local-projects/' + encodeURIComponent(el('project').value)).then(showProject);
    }); });
    el('project-file').addEventListener('change', function () { if (project) el('project-source').value = project.files[el('project-file').value] || ''; });
    el('project-save').addEventListener('click', function () { operation(function () {
      if (!project) throw new Error('Load a registered local project first');
      var filename = el('project-file').value;
      return api('/api/local-projects/' + encodeURIComponent(project.name) + '/file', {path:filename,content:el('project-source').value,digest:project.digest}, 'PUT').then(function (data) {
        showProject(data); el('project-file').value = filename; el('project-source').value = data.files[filename]; status('Local file saved atomically. Export and submit through your existing GitHub review workflow.');
      });
    }); });
    el('import').addEventListener('click', function () { operation(function () {
      var file = el('import-file').files[0];
      if (!file || file.size > 700000) throw new Error('Choose a source ZIP no larger than 700 KB');
      return file.arrayBuffer().then(function (buffer) {
        var bytes = new Uint8Array(buffer), binary = '';
        for (var i = 0; i < bytes.length; i += 4096) binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 4096));
        var body = {archive_base64:btoa(binary)}; if (el('import-digest').value.trim()) body.expected_sha256 = el('import-digest').value.trim(); return api('/api/local-projects/import', body);
      }).then(function (data) { showProject(data); return refreshProjects(data.name); }).then(function () { status('Source imported without execution or dependency installation. Review every file before testing.'); });
    }); });
    el('project-export').addEventListener('click', function () { operation(function () {
      if (!project) throw new Error('Load a registered local project first');
      if (project.files[el('project-file').value] !== el('project-source').value) throw new Error('Save local edits before exporting the project');
      return fetch('/api/local-projects/' + encodeURIComponent(project.name) + '/export', {method:'POST',credentials:'same-origin',headers:{'X-AutoStation-Local':'1'}})
        .then(function (response) { if (!response.ok) return response.json().then(function (data) { throw new Error(data.detail || 'Export refused'); }); var digest = response.headers.get('X-Content-SHA256'); el('project-revision').textContent = 'Export ZIP SHA-256: ' + digest + '. Share this digest with the immutable draft; imports never overwrite local projects.'; return response.blob(); })
        .then(function (blob) { var url = URL.createObjectURL(blob), link = document.createElement('a'); link.href = url; link.download = project.name + '.zip'; link.click(); setTimeout(function () { URL.revokeObjectURL(url); }, 1000); status('Deterministic source ZIP exported. It is not a published or approved automation release.'); });
    }); });
    el('template').addEventListener('submit', function (event) { event.preventDefault(); operation(function () {
      return api('/api/projects', {project_yaml: {name: el('template-name').value,
        owner: el('template-owner').value, description: el('template-description').value,
        classification: 'internal', runtime: el('template-runtime').value, version: '0.1.0', timeout_s: 1800},
        out_dir: 'autostation-projects', no_verify: false})
        .then(function (data) { if (!data.success) throw new Error(data.error || data.output || 'Project generation failed');
          el('output').textContent = data.output || ''; status('Project created at ' + data.out_path + '. Review the generated test output, test the business logic, and publish through your existing GitHub pipeline.'); });
    }); });
    el('goal').addEventListener('submit', function (event) { event.preventDefault(); operation(function () {
      return api('/api/sessions', {goal: el('description').value}).then(function (data) {
        session = data.session_id; current = 0; el('session').hidden = false; el('scaffold').hidden = true; el('retry').hidden = true;
        el('next').hidden = false; el('progress').textContent = 'Step 1 of 6: refine the goal'; el('output').textContent = ''; status('Design session started. Run the first step.');
      });
    }); });
    el('add').addEventListener('click', function () { operation(function () {
      if (!session) throw new Error('Start a design session first');
      return api('/api/sessions/' + encodeURIComponent(session) + '/clarify', {text: el('clarification').value})
        .then(function () { el('clarification').value = ''; status('Clarification saved. Re-run a step if it changes the design.'); });
    }); });
    function runStep(index) {
      return new Promise(function (resolve, reject) {
        if (!session || index < 0 || index >= steps.length) { reject(new Error('No design step to run')); return; }
        status('Running ' + steps[index].replace(/_/g, ' ') + '…');
        var protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
        var ws = new WebSocket(protocol + '//' + location.host + '/ws/' + encodeURIComponent(session) + '/' + steps[index]);
        var timer = setTimeout(function () { ws.close(); reject(new Error('Design step timed out. Retry after checking the LLM connection.')); }, 120000);
        var complete = false;
        ws.onmessage = function (event) { if (!host.isConnected) { clearTimeout(timer); ws.close(); reject(new Error('Left the design view')); return; } var message; try { message = JSON.parse(event.data); } catch (_) { return; }
          if (message.type === 'result') { complete = true; clearTimeout(timer); el('output').textContent = JSON.stringify(message.data, null, 2);
            current = index + 1; el('retry').hidden = false; el('next').hidden = current === steps.length;
            el('scaffold').hidden = current !== steps.length; el('progress').textContent = current === steps.length ? 'Design contract ready for review' : 'Step ' + (current + 1) + ' of 6: ' + steps[current].replace(/_/g, ' ');
            status('Step complete. Review the result and add any clarification before continuing.'); ws.close(); resolve(); }
          else if (message.type === 'error') { complete = true; clearTimeout(timer); ws.close(); reject(new Error(message.message || 'Design step failed')); }
        };
        ws.onerror = function () { clearTimeout(timer); reject(new Error('Cannot connect to local Studio')); };
        ws.onclose = function () { clearTimeout(timer); if (!complete) reject(new Error('Studio connection closed before the step completed')); };
      });
    }
    el('next').addEventListener('click', function () { operation(function () { return runStep(current); }); });
    el('retry').addEventListener('click', function () { operation(function () { return runStep(Math.max(0, current - 1)); }); });
    el('create').addEventListener('click', function () { operation(function () {
      return api('/api/sessions/' + encodeURIComponent(session) + '/scaffold', {out_dir: el('outdir').value, no_verify: el('no-verify').checked})
        .then(function (data) { el('output').textContent = data.output || data.error || ''; if (!data.success) throw new Error(data.error || 'Project generation failed'); status('Project created at ' + data.out_path + '. Review and test it before publishing through your existing pipeline.'); });
    }); });
  });
}());
