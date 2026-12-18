"""Actual safe import/edit/export API, without source execution or home writes."""
import base64
import hashlib
import io
import json
import stat
import zipfile
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from automation_studio import server, local_projects as projects

FILES = {'automation.yaml': 'name: automation-imported\nversion: 1.0.0\nruntime: python\nentrypoint: main.py\ntimeout_s: 90\n',
         'main.py': 'raise RuntimeError("Import must never execute code")\n',
         'assets/help.html': '<html>Keep this source asset</html>', 'README.md': '# Project\n'}


def archive(files=FILES, entries=None):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as zip:
        for name, text in files.items():
            zip.writestr(name, text)
        for info, value in entries or []:
            zip.writestr(info, value)
    return base64.b64encode(output.getvalue()).decode()


@pytest.fixture
def local(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    with TestClient(server.app, base_url='http://127.0.0.1', headers={'X-AutoStation-Local': '1'}) as client:
        yield client, home


def imported(client, files=FILES):
    response = client.post('/api/local-projects/import', json={'archive_base64': archive(files)})
    assert response.status_code == 200, response.text
    return response.json()


def test_import_never_executes_source_and_preserves_assets_and_repeatable_export(local):
    client, home = local
    project = imported(client)
    assert project['files'] == FILES
    assert client.get('/api/local-projects').json()[0]['name'] == 'automation-imported'
    assert client.get('/api/local-projects/automation-imported').json()['files'] == FILES
    one = client.post('/api/local-projects/automation-imported/export')
    two = client.post('/api/local-projects/automation-imported/export')
    assert one.status_code == 200 and one.content == two.content
    assert one.headers['x-content-sha256'] == hashlib.sha256(one.content).hexdigest()
    with zipfile.ZipFile(io.BytesIO(one.content)) as zip:
        assert set(zip.namelist()) == set(FILES)
        assert projects.MARKER not in zip.namelist()
        assert zip.read('assets/help.html').decode() == FILES['assets/help.html']


def test_digest_guards_atomic_edit_and_never_changes_assets(local):
    client, home = local
    project = imported(client)
    body = {'path': 'main.py', 'content': 'print("updated")\n', 'digest': project['digest']}
    response = client.put('/api/local-projects/automation-imported/file', json=body)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved['digest'] != project['digest'] and saved['files']['assets/help.html'] == FILES['assets/help.html']
    assert client.put('/api/local-projects/automation-imported/file', json=body).status_code == 409
    assert (home / 'autostation-projects/automation-imported/main.py').read_text() == body['content']
    assert not list((home / 'autostation-projects/automation-imported').glob('.edit-*'))


@pytest.mark.parametrize('path', ['../outside.py', '/outside.py', 'C:\\bad.py', 'assets/../../outside.py', '.env', 'secrets/key.txt', 'setup.py', 'node_modules/module.js', 'a//b.py'])
def test_import_refuses_unsafe_paths_and_dependency_scripts(local, path):
    client, home = local
    response = client.post('/api/local-projects/import', json={'archive_base64': archive({**FILES, path: 'unsafe'})})
    assert response.status_code in (400, 422), response.text
    assert not (home / 'autostation-projects/automation-imported').exists()


@pytest.mark.parametrize('extra', [{'Main.py': 'x'}, {'Assets/a.txt': 'a', 'assets/b.txt': 'b'},
                                   {'assets': 'file', 'assets/x.txt': 'nested'}, {'secret.key': 'secret'},
                                   {'package.json': '{"scripts":{"postinstall":"evil"}}'},
                                   {'pyproject.toml': '[build-system]\nbuild-backend="evil"'}])
def test_import_refuses_casefold_prefix_secret_and_install_hooks(local, extra):
    client, _ = local
    response = client.post('/api/local-projects/import', json={'archive_base64': archive({**FILES, **extra})})
    assert response.status_code in (400, 422), response.text


def test_zip_symlink_is_never_materialized(local):
    client, home = local
    link = zipfile.ZipInfo('linked.py')
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    response = client.post('/api/local-projects/import', json={'archive_base64': archive(entries=[(link, '/outside')])})
    assert response.status_code == 400
    assert not (home / 'autostation-projects/automation-imported').exists()


def test_zip_expansion_and_non_utf8_text_are_bounded(local):
    client, _ = local
    assert client.post('/api/local-projects/import', json={'archive_base64': archive({**FILES, 'huge.txt': 'a' * 250001})}).status_code == 422
    assert client.post('/api/local-projects/import', json={'archive_base64': archive({**FILES, 'binary.txt': b'\xff\xfe\0'})}).status_code == 422
    assert client.post('/api/local-projects/import', json={'archive_base64': 'not base64'}).status_code == 422


def test_read_and_write_cannot_address_unregistered_project_or_external_symlink(local, tmp_path):
    client, home = local
    root = home / 'autostation-projects'
    root.mkdir()
    (root / 'automation-unregistered').mkdir()
    assert client.get('/api/local-projects/automation-unregistered').status_code == 404
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / projects.MARKER).write_text('automation-linked')
    try:
        (root / 'automation-linked').symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip('symlink unavailable')
    assert client.get('/api/local-projects/automation-linked').status_code == 404


def test_mutations_require_existing_local_security_boundary(local):
    client, home = local
    data = {'archive_base64': archive()}
    assert client.post('/api/local-projects/import', json=data, headers={'X-AutoStation-Local': ''}).status_code == 403
    assert client.post('/api/local-projects/import', json=data, headers={'Origin': 'https://evil.example'}).status_code == 403
    assert client.get('/api/local-projects', headers={'Host': 'evil.example'}).status_code == 403
    assert not (home / 'autostation-projects').exists()


def test_generated_cache_and_git_state_are_not_exported(local):
    client, home = local
    imported(client)
    directory = home / 'autostation-projects/automation-imported'
    (directory / '__pycache__').mkdir()
    (directory / '__pycache__/main.pyc').write_bytes(b'cache')
    (directory / '.git').mkdir()
    (directory / '.git/config').write_text('private remote')
    response = client.post('/api/local-projects/automation-imported/export')
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as zip:
        assert set(zip.namelist()) == set(FILES)


@pytest.mark.parametrize('runtime', ['python', 'transactional', 'node'])
def test_actual_generated_templates_register_and_export(local, runtime):
    import sys
    client, home = local
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools'))
    import scaffold
    name = 'automation-generated-' + runtime
    output = home / 'autostation-projects' / name
    scaffold.scaffold({'name': name, 'description': 'Generated', 'owner': 'team@example.com', 'owner_team': 'Team',
                      'classification': 'internal', 'runtime': runtime, 'version': '1.0.0', 'timeout_s': 60}, output)
    assert projects.register(output)
    assert client.get('/api/local-projects/' + name).status_code == 200
    result = client.post('/api/local-projects/' + name + '/export')
    assert result.status_code == 200
    with zipfile.ZipFile(io.BytesIO(result.content)) as zip:
        assert '.github/workflows/automation.yml' in zip.namelist()
        assert 'README.md' in zip.namelist()


def test_bad_registered_project_does_not_hide_valid_projects(local):
    client, home = local
    imported(client)
    bad = home / 'autostation-projects/automation-broken'
    bad.mkdir()
    (bad / projects.MARKER).write_text('automation-broken')
    response = client.get('/api/local-projects')
    assert response.status_code == 200
    rows = {item['name']: item for item in response.json()}
    assert rows['automation-imported']['runtime'] == 'python' and rows['automation-broken']['error']
    assert projects.register(bad) is False


def test_node_import_refuses_install_hook_edit_atomically(local):
    client, _ = local
    files = {**FILES, 'automation.yaml': FILES['automation.yaml'].replace('runtime: python', 'runtime: node').replace('entrypoint: main.py', 'entrypoint: main.js'),
             'main.js': 'module.exports = async function () {};', 'package.json': '{"name":"example"}'}
    del files['main.py']
    project = imported(client, files)
    response = client.put('/api/local-projects/automation-imported/file', json={
        'path': 'package.json', 'content': '{"scripts":{"postinstall":"bad"}}', 'digest': project['digest']})
    assert response.status_code == 422
    assert client.get('/api/local-projects/automation-imported').json()['digest'] == project['digest']


def test_descriptor_rename_and_embedded_private_key_edit_are_refused(local):
    client, _ = local
    project = imported(client)
    for path, content in [('automation.yaml', FILES['automation.yaml'].replace('automation-imported', 'automation-other')),
                          ('main.py', 'key="' + '-----BEGIN ' + 'PRIVATE KEY-----' + '"')]:
        response = client.put('/api/local-projects/automation-imported/file', json={'path': path, 'content': content, 'digest': project['digest']})
        assert response.status_code == 422
    assert client.get('/api/local-projects/automation-imported').json()['digest'] == project['digest']


def test_external_source_symlink_and_secret_files_block_export(local, tmp_path):
    client, home = local
    imported(client)
    directory = home / 'autostation-projects/automation-imported'
    external = tmp_path / 'outside.py'
    external.write_text('private source')
    link = directory / 'linked.py'
    try:
        link.symlink_to(external)
    except (OSError, NotImplementedError):
        pytest.skip('symlinks unavailable')
    assert client.get('/api/local-projects/automation-imported').status_code == 400
    assert client.post('/api/local-projects/automation-imported/export').status_code == 400
    link.unlink()
    (directory / '.env').write_text('TOKEN=private')
    assert client.post('/api/local-projects/automation-imported/export').status_code == 400
    assert external.read_text() == 'private source'


def test_concurrent_import_cannot_overwrite_source(local):
    from concurrent.futures import ThreadPoolExecutor
    client, home = local
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post('/api/local-projects/import', json={'archive_base64': archive()}), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert (home / 'autostation-projects/automation-imported/main.py').read_text() == FILES['main.py']


def test_source_crlf_and_unicode_contents_preserved_exactly(local):
    client, home = local
    files = {**FILES, 'assets/help.html': '<html>caf\u00e9</html>\r\nSecond line\r\n'}
    project = imported(client, files)
    assert project['files']['assets/help.html'] == files['assets/help.html']
    path = home / 'autostation-projects/automation-imported/assets/help.html'
    assert path.read_bytes() == files['assets/help.html'].encode('utf-8')
    content = '<p>new</p>\r\n'
    saved = client.put('/api/local-projects/automation-imported/file', json={
        'path': 'assets/help.html', 'content': content, 'digest': project['digest']})
    assert saved.status_code == 200 and path.read_bytes() == content.encode('utf-8')
    exported = client.post('/api/local-projects/automation-imported/export')
    with zipfile.ZipFile(io.BytesIO(exported.content)) as zip:
        assert zip.read('assets/help.html') == content.encode('utf-8')
