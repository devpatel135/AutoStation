from __future__ import annotations
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import native_framework_release as native
from test_build_registry import make_repo, manifest_of, run

@pytest.fixture
def candidate(tmp_path, monkeypatch):
    source = tmp_path / 'framework'
    source.mkdir()
    package = json.loads((ROOT / 'components/execution-framework/package.json').read_text())
    files = {'package.json': json.dumps(package), 'VERSION': package['version'] + '\n',
        'index.js': 'exports.native=true;\n', 'lib/wrapper.js': 'exports.native=true;\n',
        'node_modules/playwright-core/package.json': json.dumps({'version': package['dependencies']['playwright-core']}),
        'node_modules/playwright-core/index.js': 'exports.native=true;\n', 'node/LICENSE-node.txt': 'Node fixture license', 'node/node': 'native-node-fixture'}
    for name, content in files.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    (source / 'node/node').chmod(0o755)
    monkeypatch.setattr(native, 'target', lambda: ('macos', 'arm64'))
    def runner(command, **kwargs):
        # Substitute only native Node probing; fixture never represents production evidence.
        assert command[1] == '-p' and Path(command[0]).name == 'node'
        return subprocess.CompletedProcess(command, 0, json.dumps({'platform': 'darwin', 'arch': 'arm64', 'version': 'v20.18.1'}))
    out = tmp_path / 'native'
    record = native.build(source, out, runner=runner)
    return source, out, record, runner


def test_reproducible_bytes_executable_node_and_native_probe(candidate, tmp_path):
    source, out, record, runner = candidate
    again = native.build(source, tmp_path / 'again', runner=runner)
    assert record == again
    assert (out / record['url']).read_bytes() == (tmp_path / 'again' / record['url']).read_bytes()
    assert native.load_metadata(Path(str(out / record['url']) + '.json'), out) == record
    with pytest.raises(ValueError, match='overwrite'):
        native.build(source, out, runner=runner)
    def wrong(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, json.dumps({'platform': 'win32', 'arch': 'x64', 'version': 'v20.18.1'}))
    with pytest.raises(ValueError, match='operating system'):
        native.build(source, tmp_path / 'wrong', runner=wrong)


@pytest.mark.parametrize('change', ['hash', 'path', 'platform', 'version', 'extra', 'symlink', 'corrupt', 'boolean-schema', 'list-platform'])
def test_bad_metadata_fails_closed(candidate, change, tmp_path):
    _, out, record, _ = candidate
    sidecar = Path(str(out / record['url']) + '.json')
    if change == 'hash': record['sha256'] = '0' * 64
    elif change == 'path': record['url'] = '../escape.zip'
    elif change == 'platform': record['platform'] = 'windows-x64'
    elif change == 'version': record['version'] = '8.0.0'
    elif change == 'extra': record['verified'] = True
    elif change == 'boolean-schema': record['schema_version'] = True
    elif change == 'list-platform': record['platform'] = []
    elif change == 'symlink':
        artifact = out / record['url']
        target = tmp_path / 'elsewhere.zip'
        artifact.rename(target)
        artifact.symlink_to(target)
    else: (out / record['url']).write_bytes(b'modified bytes')
    sidecar.write_text(json.dumps(record))
    with pytest.raises(ValueError):
        native.load_metadata(sidecar, out)


def test_archive_traversal_checked_even_with_correct_hash(candidate):
    _, out, record, _ = candidate
    artifact = out / record['url']
    with zipfile.ZipFile(artifact, 'a') as archive:
        archive.writestr('../escape', b'no')
    record['sha256'] = native.sha256(artifact)
    sidecar = Path(str(artifact) + '.json')
    sidecar.write_text(json.dumps(record))
    with pytest.raises(ValueError, match='Unsafe'):
        native.load_metadata(sidecar, out)


def test_release_then_pages_rebuild_preserves_native_history(candidate, tmp_path):
    _, native_out, record, _ = candidate
    repo = make_repo(tmp_path)
    (repo / 'components/execution-framework/VERSION').write_text(record['version'])
    published = tmp_path / 'published'
    result = run(repo, published, bootstrap=True, native_artifacts_dir=native_out, new_dir=tmp_path / 'new')
    assert result['ok'], result['errors']
    first = manifest_of(published)
    variant = first['components']['execution-framework']['versions'][record['version']]['platform_artifacts']
    assert variant == {'macos-arm64': {'url': record['url'], 'sha256': record['sha256']}}
    assert record['url'] in result['new_artifacts'] and record['url'] + '.json' in result['new_artifacts']
    manifest = repo / 'components/automation-registry/manifest.yaml'
    manifest.write_text((published / 'manifest.yaml').read_text())
    # Exactly the Pages contract: source manifest + immutable artifact checkout, no native input.
    rebuilt = tmp_path / 'site'
    second = run(repo, rebuilt, artifacts_dir=published, new_dir=tmp_path / 'unused')
    assert second['ok'] and not second['manifest_changed'] and not second['new_artifacts'], second
    assert (rebuilt / record['url']).read_bytes() == (published / record['url']).read_bytes()
    assert manifest_of(rebuilt)['components'] == first['components']
    assert (rebuilt / (record['url'] + '.json')).is_file()
    # Valid re-hashed metadata cannot authorize altered same-version native bytes.
    changed = tmp_path / 'changed'
    shutil.copytree(native_out, changed)
    artifact = changed / record['url']
    with zipfile.ZipFile(artifact, 'a') as archive:
        archive.writestr('new.js', b'changed')
    updated = dict(record, sha256=native.sha256(artifact))
    Path(str(artifact) + '.json').write_text(json.dumps(updated))
    denied = run(repo, tmp_path / 'denied', artifacts_dir=published, native_artifacts_dir=changed, write_manifest=manifest)
    assert not denied['ok'] and any('immutable' in error for error in denied['errors'])
    assert manifest.read_text() == (published / 'manifest.yaml').read_text()


def test_missing_or_unmatched_native_input_rejected(candidate, tmp_path):
    _, out, _, _ = candidate
    repo = make_repo(tmp_path)
    for number, source in enumerate((out, tmp_path / 'absent')):
        result = run(repo, tmp_path / f'output-{number}', bootstrap=True, native_artifacts_dir=source)
        assert not result['ok'] and any('Native' in e for e in result['errors'])


def test_existing_release_workflow_native_job_contract():
    import yaml
    jobs = yaml.safe_load((ROOT / '.github/workflows/release.yml').read_text())['jobs']
    assert jobs['registry']['needs'] == 'native-framework'
    assert jobs['native-framework']['runs-on'] == 'macos-15'
    steps = jobs['native-framework']['steps']
    assert any('npm ci' in s.get('run', '') and '--ignore-scripts' in s['run'] for s in steps)
    assert any('test "$(uname -m)" = arm64' in s.get('run', '') for s in steps)
    steps = jobs['registry']['steps']
    assert any('--native-artifacts-dir native-artifacts' in s.get('run', '') for s in steps)
    assert any(s.get('uses', '').startswith('actions/download-artifact@') and s['with']['path'] == 'native-artifacts' for s in steps)


def test_relative_paths_work_in_real_cli(candidate, tmp_path):
    import platform
    source, _, _, _ = candidate
    if platform.system() != 'Darwin' or platform.machine() not in {'arm64', 'x86_64'}:
        pytest.skip('native macOS CLI contract')
    arch = 'arm64' if platform.machine() == 'arm64' else 'x64'
    # Only the Node identity probe is a fixture executable; the CLI/staging/ZIP/sidecar run for real.
    identity = json.dumps({'platform': 'darwin', 'arch': arch, 'version': 'v20.18.1'})
    (source / 'node/node').write_text('#!/bin/sh\necho \'' + identity + '\'\n')
    result = subprocess.run([sys.executable, str(ROOT / 'tools/native_framework_release.py'),
        '--source', 'framework', '--out', 'relative-output'], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    metadata = json.loads(result.stdout)
    assert metadata['platform'] == 'macos-' + arch
    assert (tmp_path / 'relative-output' / metadata['url']).is_file()


@pytest.mark.parametrize('field,value', [('platform.json', '{"platform":"macos-x64"}'),
    ('VERSION', '9.0.0'), ('package.json', '[]'), ('package.json', 'x' * 1_000_001)])
def test_archive_identity_and_inline_metadata_caps(candidate, field, value):
    _, out, record, _ = candidate
    artifact = out / record['url']
    with zipfile.ZipFile(artifact) as archive:
        entries = [(i, archive.read(i)) for i in archive.infolist()]
    with zipfile.ZipFile(artifact, 'w') as archive:
        for info, data in entries:
            archive.writestr(info, value.encode() if info.filename == field else data)
    record['sha256'] = native.sha256(artifact)
    sidecar = Path(str(artifact) + '.json')
    sidecar.write_text(json.dumps(record))
    with pytest.raises(ValueError, match='mismatch|oversized'):
        native.load_metadata(sidecar, out)
