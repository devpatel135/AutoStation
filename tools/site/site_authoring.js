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
    function lock(on) { busy = on; ['start', 'add', 'next', 'retry', 'create', 'template-create', 'import', 'project-refresh', 'project-save', 'project-export'].forEach(function (key) { el(key).disabled = on; }); }
    function api(path, body, method) {
      return fetch(path, {method: method || (body === undefined ? 'GET' : 'POST'), credentials: 'same-origin',
        headers: {'Content-Type': 'application/json', 'X-AutoStation-Local': '1'}, body: body === undefined ? undefined : JSON.stringify(body)})
        .then(function (r) { return r.json().then(function (data) { if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail || data)); return data; }); });
    }
    function operation(fn) { if (busy) return; lock(true); Promise.resolve().then(fn).catch(function (e) { status(e.message, true); }).finally(function () { if (host.isConnected) lock(false); }); }
    api('/health').then(function (data) {
      if (!data || data.version !== '0.1.0') throw new Error('Local Studio is not available');
      el('start').disabled = false; el('template-create').disabled = false; el('import').disabled = false; el('project-refresh').disabled = false; refreshProjects(); status('Local Studio connected. Start with the process you want to automate.');
    }).catch(function () { status('Local authoring is available in the desktop companion. The published site continues to use GitHub for releases and operations.'); });
    var project = null;
    function showProject(data) {
      project = data;
      var select = el('project-file'); select.replaceChildren();
      Object.keys(data.files).sort().forEach(function (name) { var option = document.createElement('option'); option.value = name; option.textContent = name; select.append(option); });
      el('project-source').value = data.files[select.value] || '';
      el('project-revision').textContent = 'Source digest: ' + data.digest + '. Saves reject concurrent changes; reload if another editor changed the project.';
      el('project-save').disabled = false; el('project-export').disabled = false;
    }
    function refreshProjects(selected) {
      return api('/api/local-projects').then(function (items) {
        var select = el('project'); select.replaceChildren();
        var empty = document.createElement('option'); empty.value = ''; empty.textContent = items.length ? 'Choose a project' : 'No registered local projects'; select.append(empty);
        items.forEach(function (item) { var option = document.createElement('option'); option.value = item.name; option.textContent = item.name + ' (' + item.runtime + ')'; select.append(option); });
        if (selected) select.value = selected;
      }).catch(function (error) { status(error.message, true); });
    }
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
        return api('/api/local-projects/import', {archive_base64:btoa(binary)});
      }).then(function (data) { showProject(data); return refreshProjects(data.name); }).then(function () { status('Source imported without execution or dependency installation. Review every file before testing.'); });
    }); });
    el('project-export').addEventListener('click', function () { operation(function () {
      if (!project) throw new Error('Load a registered local project first');
      if (project.files[el('project-file').value] !== el('project-source').value) throw new Error('Save local edits before exporting the project');
      return fetch('/api/local-projects/' + encodeURIComponent(project.name) + '/export', {method:'POST',credentials:'same-origin',headers:{'X-AutoStation-Local':'1'}})
        .then(function (response) { if (!response.ok) return response.json().then(function (data) { throw new Error(data.detail || 'Export refused'); }); return response.blob(); })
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
