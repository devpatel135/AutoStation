"""Generated GitHub workflows stay read-only on PRs and package without deployment."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'components' / 'wrapper-core'))
import scaffold
from wrapper_core import miniyaml


def generate(tmp_path, runtime):
    project = {'name': 'automation-team-check', 'description': 'Team validation', 'owner': 'team@example.com',
               'owner_team': 'Team', 'classification': 'internal', 'runtime': runtime, 'version': '1.2.3', 'timeout_s': 90}
    out = tmp_path / runtime
    scaffold.scaffold(project, out)
    return out


@pytest.mark.parametrize('runtime', ['python', 'transactional', 'node'])
def test_github_workflow_is_rendered_pinned_and_review_gated(tmp_path, runtime):
    out = generate(tmp_path, runtime)
    text = (out / '.github/workflows/automation.yml').read_text()
    doc = miniyaml.loads(text)
    assert 'pull_request' in doc['on'] and 'push' in doc['on']
    assert doc['permissions'] == {'contents': 'read'}
    assert '$${{' not in text and '$name' not in text and '$version' not in text
    assert 'secrets.' not in text and 'pull_request_target' not in text
    verify = doc['jobs']['verify']
    assert verify['timeout-minutes'] <= 30
    assert set(verify['strategy']['matrix']['os']) == {'windows-latest', 'macos-latest'}
    steps = verify['steps']
    for step in steps:
        if 'uses' in step:
            assert re.fullmatch(r'(actions|github)/[A-Za-z0-9_-]+@[0-9a-f]{40}', step['uses'])
    checkouts = [step for step in steps if step.get('uses', '').startswith('actions/checkout@')]
    assert [step['with']['path'] for step in checkouts] == ['payload', 'platform']
    assert all(step['with']['persist-credentials'] is False for step in checkouts)
    assert 'vars.AUTOSTATION_PLATFORM_REF' in checkouts[1]['with']['ref']
    packaging = [step for step in steps if 'package.py automation' in step.get('run', '')]
    assert len(packaging) == 1 and "github.event_name == 'push'" in packaging[0]['if']
    assert 'automation-team-check payload --version' in packaging[0]['run']
    assert 'git push' not in text and 'gh release' not in text
    upload = [step for step in steps if step.get('uses', '').startswith('actions/upload-artifact@')][0]
    assert upload['if'] == packaging[0]['if']
    if runtime == 'node':
        assert 'npm ci --omit=dev --ignore-scripts' in text
        assert 'AUTOMAGIX_FRAMEWORK_DIR' in verify['env']
    else:
        assert 'WRAPPER_CORE_DIR' in verify['env'] and 'python -m pytest' in text
    readme = (out / 'README.md').read_text()
    assert 'components/automations/automation-team-check' in readme
    assert 'does not publish' in readme


@pytest.mark.skipif(not shutil.which('node'), reason='Node unavailable')
def test_generated_node_test_executes_real_starter_with_framework(tmp_path):
    out = generate(tmp_path, 'node')
    env = dict(os.environ, AUTOMAGIX_FRAMEWORK_DIR=str(ROOT / 'components/execution-framework'))
    result = subprocess.run(['node', '--test', str(out / 'test/starter.test.js')], env=env,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
