"""Native per-user launchd scheduling. Minute polling uses the shared wall-clock
schedule evaluator, so timezone and blackout semantics do not depend on launchd's
local timezone. No missed-run replay; DST repeated wall minutes execute once.
"""
from __future__ import annotations
import hashlib
import json
import os
import plistlib
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import schedule
from .paths import Paths, check_name
from .util import write_json, read_json


def due(slot, config, now):
    tz = schedule._resolve_tz(config.get('timezone'))
    local = now.astimezone(tz).replace(tzinfo=None, second=0, microsecond=0)
    if schedule.in_blackout(config.get('blackouts'), local.date()):
        return False
    return any(local in schedule.occurrences(slot, local.date() - timedelta(days=i)) for i in (0, 1))


class MacScheduler:
    def __init__(self, paths=None, runner=None, python_exe=None, agents_dir=None):
        self.paths = paths or Paths()
        self.runner = runner or (lambda args: subprocess.run(args, capture_output=True, text=True, timeout=30))
        self.python = python_exe or sys.executable
        self.agents = agents_dir or Path.home() / 'Library' / 'LaunchAgents'
        self.domain = f'gui/{os.getuid() if hasattr(os, "getuid") else 0}'

    def _label(self, name):
        return 'com.autostation.' + hashlib.sha256((str(self.paths.root.resolve()) + '/' + name).encode()).hexdigest()[:24]

    def _remove(self, name):
        label = self._label(name)
        path = self.agents / (label + '.plist')
        result = self.runner(['/bin/launchctl', 'bootout', self.domain + '/' + label])
        # launchctl returns 3/113 when the service is already absent.
        if result.returncode not in (0, 3, 113) and self.exists(name):
            raise RuntimeError('Unable to remove launchd job: ' + label)
        path.unlink(missing_ok=True)

    def _install(self, name, args, interval):
        label = self._label(name)
        self.agents.mkdir(parents=True, exist_ok=True)
        path = self.agents / (label + '.plist')
        args = ([self.python, '--module'] if getattr(sys, 'frozen', False) else [self.python, '-m']) + args
        data = {'Label': label, 'ProgramArguments': args, 'StartInterval': interval,
                'RunAtLoad': True, 'EnvironmentVariables': {'AUTOMAGIX_HOME': str(self.paths.root),
                'PYTHONPATH': str(Path(__file__).resolve().parent.parent)},
                'ProcessType': 'Background', 'WorkingDirectory': str(self.paths.root)}
        payload = plistlib.dumps(data)
        if path.exists() and path.read_bytes() == payload and self.exists(name):
            return False
        previous = path.read_bytes() if path.exists() else None
        if previous is not None:
            self._remove(name)
        path.write_bytes(payload)
        path.chmod(0o600)
        result = self.runner(['/bin/launchctl', 'bootstrap', self.domain, str(path)])
        if result.returncode:
            path.unlink(missing_ok=True)
            if previous is not None:
                path.write_bytes(previous)
                path.chmod(0o600)
                self.runner(['/bin/launchctl', 'bootstrap', self.domain, str(path)])
            raise RuntimeError('launchd registration failed; a logged-in GUI session is required')
        return True

    def exists(self, name):
        return self.runner(['/bin/launchctl', 'print', self.domain + '/' + self._label(name)]).returncode == 0

    def register(self, automation, config, force=False):
        check_name(automation)
        config = config or {}
        schedule._resolve_tz(config.get('timezone'))  # fail closed on an unknown zone
        for slot in config.get('slots') or []:
            check_name(str(slot['id']))
            schedule.occurrences(slot, datetime.now().date())
        path = self.paths.state / ('mac-schedule-' + automation + '.json')
        previous = path.read_bytes() if path.exists() else None
        write_json(path, config)
        try:
            touched = self._install(automation, ['wrapper_core.macos', automation], 60)
        except BaseException:
            if previous is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(previous)
            raise
        return [self._label(automation)] if touched else []

    def unregister(self, automation):
        check_name(automation)
        self._remove(automation)
        (self.paths.state / ('mac-schedule-' + automation + '.json')).unlink(missing_ok=True)
        return [self._label(automation)]

    def register_heartbeat(self):
        return self._install('heartbeat', ['wrapper_core', 'maintain'], 14400)

    def unregister_heartbeat(self):
        self._remove('heartbeat')

    def write_startup_script(self):
        self.register_heartbeat()
        return self.agents / (self._label('heartbeat') + '.plist')

    def remove_startup_script(self):
        self.unregister_heartbeat()

    def write_launchers(self, automation):
        check_name(automation)  # ProgramArguments supplies argv directly; no shell scripts.


def tick(automation, paths=None, now=None, run=None):
    import fcntl
    from .runner import run_automation
    paths = paths or Paths().ensure()
    config = read_json(paths.state / ('mac-schedule-' + automation + '.json'), {}) or {}
    now = now or datetime.now(timezone.utc)
    path = paths.state / ('mac-fired-' + automation + '.json')
    with open(paths.state / ('mac-tick-' + automation + '.lock'), 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        state = read_json(path, {}) or {}
        wall = now.astimezone(schedule._resolve_tz(config.get('timezone'))).strftime('%Y-%m-%dT%H:%M')
        for slot in config.get('slots') or []:
            sid = slot['id']
            if state.get(sid) == wall or not due(slot, config, now):
                continue
            state[sid] = wall
            write_json(path, state)  # reserve occurrence before side effects; no ambiguous auto-replay
            (run or run_automation)(automation, sid, paths=paths)


if __name__ == '__main__':
    check_name(sys.argv[1])
    tick(sys.argv[1])
