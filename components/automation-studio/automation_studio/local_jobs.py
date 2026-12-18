"""Explicit local authoring jobs; no dependency install, provider access or remote service.

Source execution is trusted code running as the current OS user, not an OS sandbox.
Only sanitized outcome metadata crosses the subprocess boundary; all private job data
is removed on completion. One process-wide and cross-process authoring lock is held.
"""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit
from . import local_projects as p

_MUTEX = threading.Lock()
_JOBS = {}
RESOURCE = Path(os.environ.get('AUTOSTATION_RESOURCE_ROOT', Path(__file__).resolve().parents[3]))


def environment(stage):
    env = {key: value for key, value in os.environ.items() if key in {
        'PATH','HOME','USERPROFILE','LOCALAPPDATA','APPDATA','SystemRoot','WINDIR','COMSPEC','PATHEXT','DISPLAY','WAYLAND_DISPLAY','XAUTHORITY','LANG','LC_ALL'}}
    # Disposable AutoStation/temp profile; the OS account/home remains unchanged.
    # Trusted code still has OS-account permissions, including native vault access.
    for key in ('TMPDIR', 'TMP', 'TEMP'):
        env[key] = str(stage)
    env['AUTOMAGIX_HOME'] = str(stage / 'runtime')
    env['PYTHONPATH'] = os.pathsep.join(str(RESOURCE / 'components' / name) for name in ('wrapper-core', 'automation-studio'))
    env['AUTOMAGIX_FRAMEWORK_DIR'] = str(RESOURCE / 'components/execution-framework')
    env['AUTOSTATION_RESOURCE_ROOT'] = str(RESOURCE)
    env['PYTHONNOUSERSITE'] = '1'
    return env


def node():
    bundled = RESOURCE / 'components/execution-framework/node' / ('node.exe' if os.name == 'nt' else 'node')
    result = str(bundled) if bundled.is_file() else shutil.which('node')
    p.reject(result is not None, 'Node runtime is not installed; install the supported runtime before recording', 503)
    return result


def public(job):
    snapshot = dict(job)
    if not snapshot.get('finished'):
        snapshot['state'] = 'running'
    return {key: value for key, value in snapshot.items() if key in {'id','kind','project','state','outcome','notice','digest'}}


def _cancel_execution(stage, name):
    from wrapper_core.cancellation import request
    from wrapper_core.paths import Paths
    paths = Paths(stage / 'runtime/home')
    if paths.runs.is_dir():
        for run in paths.runs.iterdir():
            if run.is_dir() and not run.is_symlink():
                request(paths, name, run.name, 'Local authoring job stopped by user or resource limit')


def _perform(job, stage, command, timeout, context, target=None):
    try:
        with context:
            env = environment(stage)
            proc = subprocess.Popen(command, cwd=stage, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    **({'start_new_session': True} if os.name != 'nt' else {}))
            job['process'] = proc
            deadline = time.monotonic() + timeout
            while proc.poll() is None:
                expired = time.monotonic() > deadline
                # Runtime logs remain private and are erased; bound accidental output growth.
                oversized = sum(f.stat().st_size for f in stage.rglob('*') if f.is_file() and not f.is_symlink()) > 10000000
                if job['cancel'].is_set() or expired or oversized:
                    job['cancel'].set()
                    if job['kind'] == 'record':
                        from wrapper_core.runner import _kill_tree
                        _kill_tree(proc)
                        proc.wait(timeout=35)
                        break
                    _cancel_execution(stage, job['project'])
                    # The existing runner owns payload process-tree termination and watchdog.
                    if expired and time.monotonic() > deadline + 45:
                        from wrapper_core.runner import _kill_tree
                        _kill_tree(proc)
                        proc.wait(timeout=35)
                        job['notice'] = 'Termination could not be confirmed by the lifecycle; check external effects before retrying'
                        break
                time.sleep(0.1)
            if job['cancel'].is_set():
                job['state'] = 'cancelled'
                job.setdefault('notice', 'Stopped locally. External effects cannot be undone; review before retrying.')
            elif proc.returncode != 0:
                job['state'] = 'failed'
                job['notice'] = 'Local job failed. Check supported runtime/browser availability and reviewed source; no raw output is exposed.'
            elif job['kind'] == 'record':
                files = p.read_files(stage / job['project'])
                p.reject(not target.exists() and not target.is_symlink(), 'Project already exists', 409)
                os.replace(stage / job['project'], target)
                (target / p.MARKER).write_text(target.name, encoding='utf-8')
                job['digest'] = p.digest(files)
                job['state'] = 'succeeded'
                job['notice'] = 'Recording imported. Typed inputs and URL paths/queries omitted; review selectors, configure placeholders, and test before sharing.'
            else:
                result = stage / 'result.json'
                p.reject(result.is_file() and result.stat().st_size <= 4096, 'Lifecycle outcome is unavailable')
                value = json.loads(result.read_text(encoding='utf-8'))
                p.reject(isinstance(value, dict) and value.get('status') in ('success','failed','escalated','skipped','cancelled','timeout','hung','dry_run'), 'Invalid lifecycle status')
                job['outcome'] = {'status': value['status'], 'exit_code': value.get('exit_code') if type(value.get('exit_code')) is int and -1 <= value['exit_code'] <= 255 else 1,
                                  'items': {k: v for k, v in value.get('items', {}).items() if k in ('total','success','failed','skipped') and type(v) is int and 0 <= v <= 100000000}}
                job['state'] = 'succeeded' if job['outcome'].get('status') == 'success' else 'failed'
                job['notice'] = 'Existing wrapper lifecycle completed in a disposable test profile. Raw output/results were discarded; credentials were not automatically enrolled. Trusted source retains your OS-account permissions.'
    except Exception:
        job['state'] = 'failed'
        job['notice'] = 'Local job could not complete safely. No imported code or dependency was installed automatically.'
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        if stage.exists():
            job['state'] = 'failed'
            job['notice'] = 'Private job artifacts could not be fully removed. Check local .job-* folders after confirming the job stopped.'
        job.pop('process', None)
        job['finished'] = True
        _MUTEX.release()


def start(kind, body, name=None):
    p.reject(isinstance(body, dict) and body.get('confirmed') is True, 'Explicit confirmation is required')
    if kind == 'record':
        p.reject(set(body) == {'confirmed','name','url','channel','timeout_s'}, 'Provide recorder name, URL, channel, timeout and confirmation')
        name = p.safe_name(body['name'])
        url = body['url']
        p.reject(isinstance(url, str) and len(url) <= 1000 and not any(ord(c) <= 32 for c in url), 'Invalid recorder start URL')
        try:
            parsed = urlsplit(url)
            p.reject(parsed.scheme == 'https' and bool(parsed.hostname) and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment, 'Recorder needs HTTPS without credentials, query or fragment')
            parsed.port
        except ValueError:
            raise p.HTTPException(422, 'Invalid recorder start URL') from None
        p.reject(body['channel'] in ('msedge','chrome','chromium'), 'Choose a supported browser channel')
        timeout = body['timeout_s']
        p.reject(type(timeout) is int and 30 <= timeout <= 900, 'Recorder duration must be 30–900 seconds')
        executable = node()
    else:
        p.reject(set(body) == {'confirmed','digest','mode','timeout_s'}, 'Provide digest, mode, timeout and confirmation')
        p.reject(body['mode'] in ('dry-run','run'), 'Choose dry-run or run')
        timeout = body['timeout_s']
        p.reject(type(timeout) is int and 1 <= timeout <= 120, 'Run duration must be 1–120 seconds')
    p.reject(_MUTEX.acquire(blocking=False), 'Another local authoring job is active', 409)
    context, stage, entered = p.locked(), None, False
    try:
        root = context.__enter__(); entered = True
        target = root / p.safe_name(name)
        if kind == 'record':
            p.reject(not target.exists() and not target.is_symlink(), 'Project already exists', 409)
        else:
            files = p.read_files(p.project_dir(name))
            p.reject(body['digest'] == p.digest(files), 'Project changed; reload before running', 409)
        stage = Path(tempfile.mkdtemp(prefix='.job-', dir=root)); stage.chmod(0o700)
        if kind == 'record':
            command = [executable, str(RESOURCE / 'components/execution-framework/bin/amx-record.js'), body['url'],
                       '--name', name, '--out', str(stage/name), '--profile', str(stage/'browser-profile'),
                       '--channel', body['channel'], '--private-inputs']
        else:
            for path, data in files.items():
                destination = stage/'payload'/path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))
            from wrapper_core import miniyaml
            descriptor = miniyaml.loads(files['automation.yaml']); descriptor['timeout_s'] = timeout
            (stage/'payload/automation.yaml').write_text(miniyaml.dumps(descriptor), encoding='utf-8')
            worker = RESOURCE / 'components/automation-studio/automation_studio/execution_worker.py'
            command = [sys.executable] + (['--tool'] if getattr(sys, 'frozen', False) else []) + [str(worker), str(stage/'payload'), str(stage/'runtime'), str(stage/'result.json'), body['mode']]
        job = {'id': uuid.uuid4().hex, 'kind': kind, 'project': name, 'state': 'running', 'cancel': threading.Event()}
        # Keep only a bounded history of safe summaries, never output or credentials.
        while len(_JOBS) >= 20:
            _JOBS.pop(next(iter(_JOBS)))
        _JOBS[job['id']] = job
        # Transfer the already-held context without entering its lock twice.
        class Held:
            def __enter__(self): return root
            def __exit__(self, *args): return context.__exit__(*args)
        threading.Thread(target=_perform, args=(job,stage,command,timeout if kind == 'record' else timeout+20,Held(),target), daemon=True).start()
        return public(job)
    except BaseException:
        if stage: shutil.rmtree(stage, ignore_errors=True)
        if entered: context.__exit__(None,None,None)
        _MUTEX.release()
        raise


def routes(app):
    @app.post('/api/authoring/record')
    def record(body: dict):
        return start('record', body)

    @app.post('/api/local-projects/{name}/execute')
    def execute(name: str, body: dict):
        return start('execute', body, name)

    @app.get('/api/authoring/jobs/{job_id}')
    def status(job_id: str):
        p.reject(job_id in _JOBS, 'Job not found; jobs are local to this companion session', 404)
        return public(_JOBS[job_id])

    @app.post('/api/authoring/jobs/{job_id}/cancel')
    def cancel(job_id: str, body: dict):
        p.reject(body == {'confirmed': True}, 'Explicit confirmation is required')
        p.reject(job_id in _JOBS, 'Job not found', 404)
        _JOBS[job_id]['cancel'].set()
        return public(_JOBS[job_id])
