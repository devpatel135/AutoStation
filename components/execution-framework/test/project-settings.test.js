'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {load} = require('../lib/project-settings');

function project(t, mutate) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'amx-settings-'));
  t.after(() => fs.rmSync(directory, {recursive: true, force: true}));
  const data = {schema_version: 1, parameters: {limit: 5}, connections: {api: {kind: 'raw', secret_ref: 'local/automation-test/api'}}};
  if (mutate) mutate(data);
  fs.writeFileSync(path.join(directory, 'autostation.settings.json'), JSON.stringify(data));
  return directory;
}

test('runtime parameters load defaults and real wrapper overrides', t => {
  const root = project(t);
  const config = load(root, {env: {AUTOMAGIX_AUTOMATION: 'automation-test', AUTOMATION_PARAM_LIMIT: '12'}});
  assert.equal(config.param('limit'), '12');
  assert.equal(config.param('absent', 'fallback'), 'fallback');
  assert.equal(load(root, {name: 'automation-test', env: {}}).param('limit'), 5);
});

test('native SDK child receives reference-only arguments and no insecure/cloud secret env', async t => {
  const root = project(t); let invocation;
  const config = load(root, {env: {AUTOMAGIX_AUTOMATION: 'automation-test', AUTOMAGIX_PYTHON: '/trusted/python',
    AUTOMAGIX_HOME: '/installed/profile', AUTOMAGIX_ALLOW_INSECURE_SECRETS: '1', CLOUD_SECRET: 'synthetic-sensitive-value'},
    execFile(exe, args, options, callback) { invocation = {exe, args, options}; callback(null, '{"value":"synthetic-private-value"}'); }});
  assert.equal(await config.raw('api'), 'synthetic-private-value');
  assert.equal(invocation.exe, '/trusted/python');
  assert.deepEqual(invocation.args.slice(0, 5), ['-m', 'wrapper_core', 'project-settings', 'credential', root]);
  assert.equal(invocation.options.env.AUTOMAGIX_HOME, '/installed/profile');
  assert.equal(invocation.options.env.CLOUD_SECRET, undefined);
  assert.equal(invocation.options.env.AUTOMAGIX_ALLOW_INSECURE_SECRETS, undefined);
  assert.ok(!JSON.stringify(invocation.args).includes('synthetic-private-value'));
});

test('child errors never expose captured secret output/backend exception', async t => {
  const root = project(t);
  const config = load(root, {name:'automation-test', env:{AUTOMAGIX_PYTHON:'/trusted/python'},
    execFile(exe, args, options, callback) { const error = new Error('synthetic-private-value'); error.stdout='synthetic-private-value'; callback(error, 'synthetic-private-value'); }});
  await assert.rejects(config.raw('api'), error => error.message === 'Native credential lookup failed' && !JSON.stringify(error).includes('synthetic-private-value'));
});

test('unexpected secret response and cross-project reference fail closed', async t => {
  const root = project(t);
  const config = load(root, {name:'automation-test', env:{AUTOMAGIX_PYTHON:'/trusted/python'},
    execFile(exe, args, options, callback) { callback(null, '{"unexpected":"synthetic-private-value"}'); }});
  await assert.rejects(config.raw('api'), /invalid response/);
  const bad = project(t, data => { data.connections.api.secret_ref='local/automation-other/api'; });
  assert.throws(() => load(bad,{name:'automation-test'}), /safely/);
});
