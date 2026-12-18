"""Provider integration: metadata edits require PRs; explicit runs use protected triggers."""
import copy
import json
import pytest
from registry import ci_ops, ops
from registry.ops import OpError
from registry.ci_ops import GitHub
from wrapper_core import miniyaml
from test_github_mode import ENV, FakeGitHub
from test_authoring_ops import pipeline


def remote(tmp_path, manifest):
    path = tmp_path / 'manifest.yaml'
    text = miniyaml.dumps(manifest)
    path.write_text(text)
    fake = FakeGitHub({ENV['MANIFEST_PATH']: text})
    return path, fake, GitHub(ENV, http=fake)


def test_policy_denial_happens_before_any_provider_write_or_read(tmp_path, manifest):
    manifest['operator_access'] = {'enforced': True, 'roles': {'operator': {
        'members': ['github:bob'], 'actions': ['edit-automation'], 'targets': ['auto-a']}}}
    path, fake, api = remote(tmp_path, manifest)
    before = path.read_text()
    with pytest.raises(OpError, match='not authorized'):
        ci_ops.run_action({**ENV, 'GITHUB_ACTIONS': 'true', 'ACTION': 'edit-automation', 'TARGET': 'auto-a',
                           'REASON': 'Change metadata', 'PARAMS': '{"description":"Changed"}'}, path, api=api)
    assert fake.calls == [] and path.read_text() == before


def test_authorized_metadata_edit_opens_reviewed_pr_without_changing_main(tmp_path, manifest):
    path, fake, api = remote(tmp_path, manifest)
    before = copy.deepcopy(fake.branches['main'])
    result = ci_ops.run_action({**ENV, 'ACTION': 'edit-automation', 'TARGET': 'auto-a', 'REASON': 'Update process purpose',
                               'PARAMS': '{"description":"New purpose"}'}, path, api=api)
    assert result['changed'] and result['mr_url']
    assert fake.branches['main'] == before
    assert len(fake.prs) == 1 and not fake.dispatches
    branch = fake.branches[result['branch']]
    assert miniyaml.loads(branch[ENV['MANIFEST_PATH']])['automations']['auto-a']['description'] == 'New purpose'
    assert not [call for call in fake.calls if call[0] == 'PUT' and '/merge' in call[1]]


def test_named_pipeline_run_uses_protected_triggers_and_preserves_lineage(tmp_path, manifest):
    definition = pipeline(manifest)
    ops.apply_action(manifest, 'upsert-pipeline', 'invoice-chain', 'Reviewed pipeline', definition)
    path, fake, api = remote(tmp_path, manifest)
    before = copy.deepcopy(fake.branches['main'])
    result = ci_ops.run_action({**ENV, 'ACTION': 'pipeline-run', 'TARGET': 'invoice-chain', 'REASON': 'Run approved batch', 'PARAMS': '{}'}, path, api=api)
    assert result['changed'] and result['trigger']['pipeline'] == 'invoice-chain'
    trigger_doc = json.loads(fake.branches['triggers']['components/automation-registry/triggers.json'])
    trigger = trigger_doc['triggers'][0]
    assert trigger['pipeline_step'] == 0 and trigger['pipeline_run'] and trigger['pipeline_digest']
    assert trigger['ring'] == 'dev'
    assert fake.branches['main'] == before and not fake.prs
    assert fake.dispatches


def test_pipeline_run_does_not_allow_inline_definition_override(tmp_path, manifest):
    definition = pipeline(manifest)
    ops.apply_action(manifest, 'upsert-pipeline', 'invoice-chain', 'Reviewed pipeline', definition)
    path, fake, api = remote(tmp_path, manifest)
    with pytest.raises(OpError, match='does not accept'):
        ci_ops.run_action({**ENV, 'ACTION': 'pipeline-run', 'TARGET': 'invoice-chain', 'REASON': 'Unsafe override',
                           'PARAMS': '{"steps":[]}'}, path, api=api)
    assert not [call for call in fake.calls if call[0] in ('POST', 'PUT')]


@pytest.mark.parametrize('action,reference_permission', [('upsert-pipeline', 'pipeline-use'), ('pipeline-run', 'trigger-add')])
def test_pipeline_target_permission_cannot_tunnel_into_another_team(tmp_path, manifest, action, reference_permission):
    definition = pipeline(manifest)
    ops.apply_action(manifest, 'upsert-pipeline', 'invoice-chain', 'Reviewed pipeline', definition)
    manifest['operator_access'] = {'enforced': True, 'roles': {'team': {
        'members': ['github:alice'], 'actions': [action, reference_permission], 'targets': ['invoice-*']}}}
    path, fake, api = remote(tmp_path, manifest)
    with pytest.raises(OpError, match='not authorized'):
        ci_ops.run_action({**ENV, 'GITHUB_ACTIONS': 'true', 'ACTION': action, 'TARGET': 'invoice-chain', 'REASON': 'Scoped request',
                           'PARAMS': json.dumps(definition) if action == 'upsert-pipeline' else '{}'}, path, api=api)
    assert not [call for call in fake.calls if call[0] in ('POST', 'PUT')]
