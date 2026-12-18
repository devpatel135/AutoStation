"""Existing GitOps operation dispatch for reviewed authoring, no separate state store."""
import copy
import hashlib
import json
import pytest
from registry import ops, checks


def pipeline(manifest, enabled=True):
    for entry in manifest['automations'].values():
        if not any(slot['id'] == 'poll' for slot in entry['schedule']['slots']):
            entry['schedule']['slots'].append({'id': 'poll', 'type': 'poll', 'every_minutes': 5, 'params': {}})
    return {'description': 'Run the second automation after first', 'owner': 'team@example.com',
            'model': 'event-chain', 'enabled': enabled,
            'steps': [{'automation': 'auto-a', 'slot': 'poll', 'ring': 'dev', 'params': {}, 'on_status': 'success'},
                      {'automation': 'auto-b', 'slot': 'poll', 'ring': 'dev', 'params': {'batch': 'daily'}, 'on_status': 'success'}]}


def test_create_via_existing_dispatch_paused_and_valid(manifest):
    result = ops.apply_action(manifest, 'new-automation', 'automation-created', 'Team onboarding',
        {'description': 'A new team process', 'owner': 'team@example.com', 'owner_team': 'Team',
         'classification': 'internal', 'platforms': ['windows', 'macos']})
    assert result.manifest_changed
    entry = manifest['automations']['automation-created']
    assert entry['status'] == 'paused' and entry['rings'] == {} and entry['versions'] == {}
    assert entry['platforms'] == ['macos', 'windows']
    assert checks.validate_all(manifest).ok


@pytest.mark.parametrize('params', [
    {'owner': 'bad', 'description': 'x'}, {'owner': 'team@example.com', 'description': ''},
    {'owner': 'team@example.com', 'description': 'x', 'classification': 'classified'},
    {'owner': 'team@example.com', 'description': 'x', 'platforms': ['linux']},
])
def test_create_invalid_is_atomic(manifest, params):
    before = copy.deepcopy(manifest)
    with pytest.raises(ops.OpError):
        ops.apply_action(manifest, 'new-automation', 'automation-created', 'Reason', params)
    assert manifest == before


def test_edit_metadata_schedule_and_classification_is_valid_atomic(manifest):
    schedule = {'timezone': 'UTC', 'slots': [{'id': 'daily', 'type': 'daily', 'time': '11:30', 'params': {}}]}
    ops.apply_action(manifest, 'edit-automation', 'auto-a', 'Adjust ownership and schedule',
                     {'owner': 'new@example.com', 'data_classification': 'confidential', 'schedule': schedule, 'platforms': ['windows']})
    assert manifest['automations']['auto-a']['schedule'] == schedule
    assert manifest['automations']['auto-a']['catalog']['data_classification'] == 'confidential'
    assert checks.validate_all(manifest).ok
    before = copy.deepcopy(manifest)
    with pytest.raises(ops.OpError):
        ops.apply_action(manifest, 'edit-automation', 'auto-a', 'Invalid mutation', {'owner': 'invalid'})
    assert before == manifest


def test_edit_cannot_change_releases_or_skip_reason(manifest):
    with pytest.raises(ops.OpError, match='does not accept'):
        ops.apply_action(manifest, 'edit-automation', 'auto-a', 'Try', {'rings': {'broad': '9.9.9'}})
    with pytest.raises(ops.OpError, match='reason'):
        ops.apply_action(manifest, 'edit-automation', 'auto-a', '', {'description': 'New'})


def test_pipeline_save_run_lineage_and_delete(manifest):
    definition = pipeline(manifest)
    result = ops.apply_action(manifest, 'upsert-pipeline', 'invoice-chain', 'Review pipeline', definition)
    assert result.manifest_changed and checks.validate_all(manifest).ok
    doc = {'schema_version': 1, 'triggers': []}
    result = ops.apply_action(manifest, 'pipeline-run', 'invoice-chain', 'Run batch', {}, triggers_doc=doc, actor='operator')
    assert result.triggers_changed and not result.manifest_changed
    trigger = doc['triggers'][0]
    assert trigger['pipeline'] == 'invoice-chain' and trigger['pipeline_step'] == 0 and trigger['depth'] == 0
    assert trigger['automation'] == 'auto-a' and trigger['ring'] == 'dev'
    assert trigger['pipeline_digest'] == hashlib.sha256(json.dumps(manifest['pipelines']['invoice-chain'],sort_keys=True,separators=(',', ':')).encode()).hexdigest()
    ops.apply_action(manifest, 'delete-pipeline', 'invoice-chain', 'Retire chain')
    assert 'invoice-chain' not in manifest['pipelines']


def test_pipeline_defaults_disabled_and_run_requires_optin(manifest):
    definition = pipeline(manifest)
    del definition['enabled']
    ops.apply_action(manifest, 'upsert-pipeline', 'invoice-chain', 'Save draft', definition)
    assert manifest['pipelines']['invoice-chain']['enabled'] is False
    with pytest.raises(ops.OpError, match='disabled'):
        ops.apply_action(manifest, 'pipeline-run', 'invoice-chain', 'Run', {}, triggers_doc={'triggers': []})


@pytest.mark.parametrize('change', [
    {'automation': 'unknown'}, {'slot': 'daily'}, {'ring': 'unknown'},
    {'params': {'password': {}}}, {'params': {'x': float('nan')}}, {'on_status': 'finished'},
])
def test_pipeline_references_and_scalars_are_validated(manifest, change):
    definition = pipeline(manifest)
    definition['steps'][1].update(change)
    with pytest.raises(ops.OpError):
        ops.apply_action(manifest, 'upsert-pipeline', 'invoice-chain', 'Invalid chain', definition)
    assert not manifest.get('pipelines')


def test_pipeline_rejects_loops_and_mixed_rings(manifest):
    definition = pipeline(manifest)
    definition['steps'][1]['automation'] = 'auto-a'
    with pytest.raises(ops.OpError, match='loops'):
        ops.apply_action(manifest, 'upsert-pipeline', 'invoice-chain', 'Invalid loop', definition)
    definition['steps'][1]['automation'] = 'auto-b'
    definition['steps'][1]['ring'] = 'pilot'
    with pytest.raises(ops.OpError, match='same ring'):
        ops.apply_action(manifest, 'upsert-pipeline', 'invoice-chain', 'Invalid rings', definition)


def test_schema_rejects_unknown_pipeline_fields_and_missing_slot(manifest):
    definition = pipeline(manifest)
    definition['steps'][1]['unknown'] = 'bad'
    manifest['pipelines'] = {'invoice-chain': definition}
    assert checks.schema_errors(manifest)
    del definition['steps'][1]['unknown']
    del definition['steps'][1]['slot']
    assert checks.schema_errors(manifest)


@pytest.mark.parametrize('fields', [
    {'schedule': {'timezone': 'Nowhere/Invalid', 'slots': []}}, {'schedule': []},
    {'catalog': ['invalid']}, {'platforms': [None]}, {'data_classification': 'invalid'},
])
def test_malformed_edits_refused_without_partial_mutation(manifest, fields):
    before = copy.deepcopy(manifest)
    with pytest.raises(ops.OpError):
        ops.apply_action(manifest, 'edit-automation', 'auto-a', 'Bad configuration', fields)
    assert manifest == before
