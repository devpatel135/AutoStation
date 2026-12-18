"""Production registry delivery must not silently bypass ring promotion."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'components' / 'wrapper-core'))
from wrapper_core import miniyaml
import build_registry
from test_build_registry import make_repo, manifest_of


def test_delivery_workflow_never_passes_auto_promote():
    workflow = miniyaml.loads((ROOT / '.github/workflows/release.yml').read_text(encoding='utf-8'))
    commands = [step['run'] for job in workflow['jobs'].values() for step in job.get('steps', []) if 'run' in step]
    package_commands = [command for command in commands if 'tools/build_registry.py' in command]
    assert package_commands
    for command in package_commands:
        assert '--auto-promote' not in command
        assert '--bootstrap-rings dev' in command


def test_first_delivery_cli_bootstrap_keeps_production_rings_unassigned(tmp_path):
    repo = make_repo(tmp_path)
    out = tmp_path / 'registry'
    assert build_registry.main(['--repo', str(repo), '--out', str(out), '--bootstrap', '--bootstrap-rings', 'dev']) == 0
    manifest = manifest_of(out)
    for collection in ('automations', 'components'):
        for entry in manifest[collection].values():
            assert set(entry['rings']) == {'dev'}
