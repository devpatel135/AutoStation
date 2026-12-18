"""Authoring stays in the existing Pages theme and provider-reviewed action flow."""
import json
import re
import shutil
import subprocess
from pathlib import Path
import pytest
from registry import ops
from registry.portal import manage
from wrapper_core import miniyaml

ROOT = Path(__file__).resolve().parents[3]


def test_managed_panel_escapes_every_embedded_untrusted_value(manifest):
    hostile = '</script><script>alert(1)</script><img src=x onerror=alert(2)>'
    manifest['pipelines'] = {hostile: {'description': hostile}}
    manifest['operator_access'] = {'roles': {hostile: {'members': [hostile]}}}
    config = {'platform': 'github', 'github_repo': 'owner/repo', 'ops_workflow': 'ops-action.yml',
              'manifest_path': 'manifest.yaml', 'ops_ref': 'main'}
    panel = manage.panel(manifest, config)
    assert '<script>alert(1)' not in panel and '<img src=x' not in panel
    raw = re.search(r'id="managed-data">(.*?)</script>', panel, re.S).group(1)
    assert '<' not in raw and '>' not in raw
    restored = json.loads(raw)
    assert restored['pipelines'][hostile]['description'] == hostile
    assert '<html' not in panel and '<style' not in panel
    assert 'class="ibody panel"' in panel


def test_every_operator_action_is_available_in_existing_workflow():
    workflow = miniyaml.loads((ROOT / '.github/workflows/ops-action.yml').read_text())
    available = set(workflow['on']['workflow_dispatch']['inputs']['action']['options'])
    assert set(ops.ACTION_PARAMS) <= available
    assert workflow['jobs']['apply']['if'] == "${{ github.ref == 'refs/heads/main' }}"


@pytest.mark.skipif(not shutil.which('node'), reason='Node unavailable')
def test_managed_form_examples_use_exact_registry_operation_fields():
    source = manage.SCRIPT
    expression = source.split('var examples = ', 1)[1].split(';\n  var help', 1)[0]
    proc = subprocess.run(['node', '-e', 'console.log(JSON.stringify(' + expression + '));'],
                          capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    examples = json.loads(proc.stdout)
    for action, params in examples.items():
        assert action in ops.ACTION_PARAMS
        assert set(params) <= ops.ACTION_PARAMS[action], (action, params)
    assert examples['upsert-pipeline']['enabled'] is False
    assert 'classification' in examples['new-automation']
    assert 'Authorization' not in manage.SCRIPT and 'localStorage' not in manage.SCRIPT


def test_checkpoint_controls_show_exact_waiting_gate_without_prepared_results():
    from registry.portal import manage
    import json,re
    run_id='a'*32
    state={'pipeline':'invoice-chain','digest':'b'*64,'status':'waiting_approval','step':0,'next_step':1,
        'steps':{'0':{'status':'success','run_id':'run-source'}},'next_params':{'record_id':'PRIVATE-PREPARED-RESULT'}}
    html=manage.panel({}, {}, {run_id:state})
    embedded=re.search(r'id="managed-data">(.*?)</script>',html,re.S).group(1)
    data=json.loads(embedded)
    assert data['pipeline_runs'][run_id]['status']=='waiting_approval'
    assert data['pipeline_runs'][run_id]['next_step']==1 and 'PRIVATE-PREPARED-RESULT' not in html
    assert 'managed-runs' in html and 'Prepare ' in manage.SCRIPT and 'pipeline_run:id' in manage.SCRIPT
