"""Durable bounded named-chain projection, stored in existing protected triggers.json.

Telemetry remains advisory unless the definition opts into current enrolled-device
signature verification. A checkpoint must be persisted before the feed is published.
"""
from __future__ import annotations
import copy
import re
from datetime import timedelta
from wrapper_core import pipelines as contract
from .common import iso, parse_iso


class Projection:
    def __init__(self, existing, manifest, now, add, definition, digest):
        self.manifest, self.now, self.add = manifest, now, add
        self.definition, self.digest = definition, digest
        self.runs = {}
        for run_id, state in ((existing or {}).get('pipeline_runs') or {}).items():
            try:
                if (re.fullmatch(r'[0-9a-f]{32}', run_id) and isinstance(state, dict)
                        and now - timedelta(days=7) <= parse_iso(state['created_at']) <= now + timedelta(minutes=5)):
                    self.runs[run_id] = copy.deepcopy(state)
            except (TypeError, ValueError, KeyError):
                continue
            if len(self.runs) >= 500:
                break

    def observe(self, run, parent, definition, depth):
        run_id, index = run['pipeline_run'], run['pipeline_step']
        name, digest = run['pipeline'], run['pipeline_digest']
        if definition.get('require_authenticated_runs'):
            from wrapper_core.telemetry_identity import verify_run
            if not verify_run(run, self.manifest):
                return
        state = self.runs.get(run_id)
        if state is None:
            if len(self.runs) >= 500:
                return
            state = self.runs[run_id] = {'pipeline': name, 'digest': digest, 'status': 'running',
                'step': index, 'created_at': parent['created_at'], 'updated_at': iso(self.now), 'steps': {}}
        if state.get('pipeline') != name or state.get('digest') != digest or state.get('status') in contract.TERMINAL:
            return
        step_state = state.setdefault('steps', {}).get(str(index), {})
        if step_state.get('run_id'):
            return  # completion is immutable; duplicate/contradictory telemetry cannot advance twice
        if state.get('step', index) != index:
            return
        current = definition['steps'][index]
        state['steps'][str(index)] = {'status': run['status'], 'trigger_id': parent['id'], 'run_id': run['run_id']}
        state['updated_at'] = iso(self.now)
        if run['status'] == 'cancelled':
            state['status'] = 'cancelled'
            return
        if current.get('on_status', 'success') not in ('any', run['status']):
            state['status'] = 'failed'
            return
        if index + 1 == len(definition['steps']):
            state['status'] = 'succeeded' if run['status'] == 'success' else 'failed'
            return
        if depth > 3:
            state['status'] = 'failed'
            return
        following = definition['steps'][index + 1]
        try:
            status, params = contract.prepare(following, run.get('result') or {})
        except (ValueError,TypeError):
            state['status']='mapping_failed'
            return
        if status != 'ready':
            state['status'] = status
            return
        state.update(next_step=index + 1, next_params=params, source_run_id=run['run_id'], status='ready')
        self.advance(run_id, state)

    def advance(self, run_id, state):
        name, digest = state.get('pipeline'), state.get('digest')
        definition = self.definition(self.manifest, name)
        try:
            current_digest=self.digest(self.manifest,name)
        except (ValueError,TypeError,KeyError):
            current_digest=None
        if current_digest != digest:
            state['status'] = 'stale'
            state.pop('next_params', None)
            return
        if not definition:
            return  # pause blocks work without invalidating matching release lineage
        index = state['next_step']
        following = definition['steps'][index]
        if following.get('approval_required'):
            decision = contract.decision_for(self.manifest, name, run_id, index, digest)
            if not decision:
                state['status'] = 'waiting_approval'
                return
            if decision['decision'] == 'reject':
                state['status'] = 'rejected'
                state.pop('next_params', None)
                return
        from .triggers import _entry
        entry = _entry(following['automation'], following['slot'], state['next_params'], self.now,
            'pipeline:' + name, index, pipeline=name, pipeline_run=run_id, pipeline_step=index,
            pipeline_digest=digest, ring=following['ring'], source_run_id=state['source_run_id'])
        self.add(entry, ('pipeline', name, run_id, index, digest))
        state['steps'][str(index)] = {'status': 'queued', 'trigger_id': entry['id']}
        state.update(status='running', step=index, updated_at=iso(self.now))
        for key in ('next_step', 'next_params', 'source_run_id'):
            state.pop(key, None)

    def recover(self):
        for run_id, state in self.runs.items():
            if state.get('status') in ('waiting_approval', 'ready'):
                self.advance(run_id, state)
            elif state.get('status') not in contract.TERMINAL:
                try:
                    current=self.digest(self.manifest,state.get('pipeline'))
                except (ValueError,TypeError,KeyError):
                    current=None
                if current != state.get('digest'):
                    state['status']='stale'
        return self.runs
