"""Exact-run cancellation through local control or the existing signed registry.

Cancellation stops future local payload work. It cannot undo external effects or
promise delivery while the endpoint or GitHub Pages is unreachable.
"""
from __future__ import annotations
import argparse
import json
import re
import time
from datetime import timedelta
from pathlib import Path
from . import selfheal, trust, secrets
from .paths import Paths, check_name
from .util import atomic_write_text, iso, parse_iso, utcnow

RUN_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$')


def validate(value):
    if not isinstance(value, dict) or set(value) != {'run_id', 'requested_at', 'expires_at', 'reason'}:
        raise ValueError('cancellation requires run_id, requested_at, expires_at and reason')
    if not isinstance(value['run_id'], str) or not RUN_ID.fullmatch(value['run_id']) or '..' in value['run_id']:
        raise ValueError('invalid cancellation run ID')
    if not isinstance(value['reason'], str) or not 1 <= len(value['reason']) <= 300 or any(ord(c) < 32 for c in value['reason']):
        raise ValueError('cancellation requires a single-line reason up to 300 characters')
    try:
        start, end = parse_iso(value['requested_at']), parse_iso(value['expires_at'])
        if not 0 < (end-start).total_seconds() <= 3600:
            raise ValueError('cancellation lifetime must be at most one hour')
    except (TypeError, AttributeError, OverflowError) as exc:
        raise ValueError('invalid cancellation timestamps') from exc
    return value


def request(paths, name, run_id, reason):
    check_name(name)
    now = utcnow()
    value = validate({'run_id': run_id, 'requested_at': iso(now), 'expires_at': iso(now+timedelta(hours=1)), 'reason': reason})
    directory = paths.state / 'cancellations'
    if paths.state.is_symlink() or directory.is_symlink():
        raise ValueError('cancellation state cannot be a symlink')
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    destination = directory / (name+'.json')
    if destination.is_symlink():
        raise ValueError('cancellation request cannot be a symlink')
    atomic_write_text(destination, json.dumps(value))
    destination.chmod(0o600)
    return value


def hold_path(paths, name):
    return paths.state / 'cancellation-holds' / (check_name(name)+'.json')


def mark_pending(paths, name, run_id, reason):
    destination = hold_path(paths, name)
    if destination.parent.is_symlink() or destination.is_symlink():
        raise ValueError('Cancellation hold cannot be a symlink')
    atomic_write_text(destination, json.dumps({'run_id': run_id, 'reason': reason,
                      'notice': 'Termination pending or unconfirmed. Operator reconciliation required.'}))
    destination.chmod(0o600)


class Monitor:
    def __init__(self, paths, name, run_id, cfg, *, clock=time.monotonic):
        self.paths, self.name, self.run_id, self.cfg = paths, name, run_id, cfg
        self.clock, self.next_remote = clock, 0.0
        self.reason = ''

    def matches(self, value):
        try:
            validate(value)
            now = utcnow()
            return value['run_id'] == self.run_id and parse_iso(value['requested_at']) <= now < parse_iso(value['expires_at'])
        except (ValueError, TypeError):
            return False

    def poll(self):
        local = self.paths.state / 'cancellations' / (self.name+'.json')
        try:
            if not local.is_symlink() and local.is_file() and local.stat().st_size <= 4096:
                value = json.loads(local.read_text(encoding='utf-8'))
                if self.matches(value):
                    self.reason = value['reason']
                    return True
        except (ValueError, OSError):
            pass
        if self.clock() < self.next_remote:
            return False
        self.next_remote = self.clock()+15
        # Remote termination is privileged: never act on unsigned/advisory data.
        try:
            keys, base = trust.configured_keys(self.cfg), self.cfg.get('registry_url')
            if not keys or not base:
                return False
            token = secrets.get_registry_token(self.paths)
            # Reuse the verified cache and replay floors from normal self-heal.
            manifest, offline = selfheal.fetch_manifest(self.paths, base, token, cfg=self.cfg,
                                                       timeout_s=2, retries=1)
            if offline:
                return False
            value = (selfheal.mf.automation(manifest, self.name) or {}).get('cancellation')
            if self.matches(value):
                self.reason = value['reason']
                return True
        except Exception:
            # Network, malformed or untrusted control data must not kill a run.
            pass
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('automation')
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--reason', required=True)
    args = parser.parse_args(argv)
    try:
        value = request(Paths(), args.automation, args.run_id, args.reason)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps({'requested': True, **value}))
    return 0
