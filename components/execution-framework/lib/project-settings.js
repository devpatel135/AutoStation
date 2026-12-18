'use strict';
/** Reference-only project settings. Credential values are captured from a narrow
 * native Python SDK child pipe; never sent to the Studio API, argv or telemetry.
 */
const fs = require('node:fs');
const path = require('node:path');
const childProcess = require('node:child_process');
const wrapper = require('./wrapper');

function load(directory, deps = {}) {
  const root = path.resolve(directory);
  const settingsFile = path.join(root, 'autostation.settings.json');
  let data = {schema_version: 1, parameters: {}, connections: {}};
  let descriptor;
  try {
    // The wrapper exports the trusted automation name. Standalone callers must supply
    // a name explicitly; settings cannot choose another project's native vault target.
    descriptor = deps.name || (deps.env || process.env).AUTOMAGIX_AUTOMATION;
    if (fs.existsSync(settingsFile)) {
      const info = fs.lstatSync(settingsFile);
      if (info.isSymbolicLink() || !info.isFile() || info.size > 250000) throw new Error('unsafe');
      data = JSON.parse(fs.readFileSync(settingsFile, 'utf8'));
    }
    if (!descriptor || !/^automation-[a-z0-9]+(?:-[a-z0-9]+)*$/.test(descriptor) ||
        data.schema_version !== 1 || Object.keys(data).sort().join() !== 'connections,parameters,schema_version') throw new Error('shape');
    for (const key of ['parameters', 'connections']) if (!data[key] || Array.isArray(data[key]) || typeof data[key] !== 'object') throw new Error('shape');
    if (Object.keys(data.parameters).length > 30 || Object.keys(data.connections).length > 20) throw new Error('bounds');
    for (const [key, value] of Object.entries(data.parameters)) {
      if (!/^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(key) || ['constructor','prototype','__proto__'].includes(key.toLowerCase()) || /password|passwd|secret|token|credential|authorization|api.?key|cookie/i.test(key) ||
          (value !== null && !['string', 'number', 'boolean'].includes(typeof value)) ||
          (typeof value === 'number' && !Number.isFinite(value)) || String(value).length > 2000) throw new Error('parameter');
    }
    for (const [alias, profile] of Object.entries(data.connections)) {
      if (!/^[a-z][a-z0-9-]{0,39}$/.test(alias) || !profile || typeof profile !== 'object' ||
          Object.keys(profile).sort().join() !== 'kind,secret_ref' || !['raw', 'username-password'].includes(profile.kind) ||
          profile.secret_ref !== `local/${descriptor}/${alias}`) throw new Error('reference');
    }
  } catch (_) { throw new Error('Project settings could not be loaded safely'); }
  const env = deps.env || process.env;
  function reference(alias, kind) {
    const profile = Object.prototype.hasOwnProperty.call(data.connections, alias) && data.connections[alias];
    if (!profile || (kind && profile.kind !== kind)) throw new Error('Project connection is missing or has a different kind');
    return profile.secret_ref;
  }
  function read(alias, kind) {
    reference(alias, kind);
    const python = env.AUTOMAGIX_PYTHON;
    if (!python || !path.isAbsolute(python)) return Promise.reject(new Error('Start this automation through the AutoStation wrapper to access native credentials'));
    const args = (env.AUTOMAGIX_PYTHON_FROZEN === '1' ? ['--module', 'wrapper_core'] : ['-m', 'wrapper_core'])
      .concat(['project-settings', 'credential', root, alias]);
    const allowed = new Set(['PATH','HOME','USERPROFILE','LOCALAPPDATA','APPDATA','TEMP','TMP','TMPDIR','SystemRoot','SYSTEMROOT','WINDIR','LANG','LC_ALL','AUTOMAGIX_HOME','PYTHONPATH']);
    const childEnv = Object.fromEntries(Object.entries(env).filter(([key]) => allowed.has(key)));
    const exec = deps.execFile || childProcess.execFile;
    return new Promise((resolve, reject) => {
      exec(python, args, {env: childEnv, windowsHide: true, timeout: 30000, maxBuffer: 16384}, (error, stdout) => {
        // Never attach the child error object/stdout/stderr: it may contain credential material.
        if (error) { reject(new Error('Native credential lookup failed')); return; }
        try {
          const result = JSON.parse(stdout);
          const valid = kind === 'raw' ? Object.keys(result).join() === 'value' && typeof result.value === 'string' :
            Object.keys(result).sort().join() === 'password,username' && typeof result.username === 'string' && typeof result.password === 'string';
          if (!valid) throw new Error('invalid');
          resolve(kind === 'raw' ? result.value : result);
        } catch (_) { reject(new Error('Native credential lookup returned an invalid response')); }
      });
    });
  }
  return Object.freeze({
    param(name, fallback = null) { const source = deps.param || wrapper.param; return source(name, Object.prototype.hasOwnProperty.call(data.parameters, name) ? data.parameters[name] : fallback, env); },
    reference, raw: alias => read(alias, 'raw'), credential: alias => read(alias, 'username-password'),
  });
}
module.exports = {load};
