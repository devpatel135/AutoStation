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
    function lock(on) { busy = on; ['start', 'add', 'next', 'retry', 'create', 'template-create'].forEach(function (key) { el(key).disabled = on; }); }
    function api(path, body) {
      return fetch(path, {method: body === undefined ? 'GET' : 'POST', credentials: 'same-origin',
        headers: {'Content-Type': 'application/json', 'X-AutoStation-Local': '1'}, body: body === undefined ? undefined : JSON.stringify(body)})
        .then(function (r) { return r.json().then(function (data) { if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail || data)); return data; }); });
    }
    function operation(fn) { if (busy) return; lock(true); Promise.resolve().then(fn).catch(function (e) { status(e.message, true); }).finally(function () { if (host.isConnected) lock(false); }); }
    api('/health').then(function (data) {
      if (!data || data.version !== '0.1.0') throw new Error('Local Studio is not available');
      el('start').disabled = false; el('template-create').disabled = false; status('Local Studio connected. Start with the process you want to automate.');
    }).catch(function () { status('Local authoring is available in the desktop companion. The published site continues to use GitHub for releases and operations.'); });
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
