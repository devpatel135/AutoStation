"""Mock-only native vault integration: no test touches the host vault or sends a PR."""
import io
import json
import zipfile
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from automation_studio import server, project_settings as settings
from .test_local_projects import local, imported, FILES, archive


class Vault:
    def __init__(self):
        self.data = {}; self.calls = []
    def credman_read(self, target):
        self.calls.append(('read', target)); return self.data.get(target)
    def credman_write(self, target, value):
        self.calls.append(('write', target)); self.data[target] = value
    def credman_delete(self, target):
        self.calls.append(('delete', target)); return self.data.pop(target, None) is not None


@pytest.fixture
def vault(monkeypatch):
    value = Vault()
    monkeypatch.setattr(settings, 'vault', lambda: value)
    return value


def save(client, project, alias='api', **fields):
    return client.put('/api/local-projects/automation-imported/connections/' + alias,
                      json={'digest': project['digest'], 'kind': 'raw', 'value': 'synthetic-private-value', **fields})


def test_secret_never_in_responses_source_export_or_logs_and_ref_survives_restart(local, vault, caplog):
    client, home = local
    project = imported(client)
    response = save(client, project)
    assert response.status_code == 200, response.text
    assert response.json()['connections'][0]['status'] == 'configured'
    assert vault.data['AUTOMAGIX/cred/local/automation-imported/api'] == 'synthetic-private-value'
    assert 'synthetic-private-value' not in response.text + caplog.text
    with TestClient(server.app, base_url='http://127.0.0.1') as second:
        state = second.get('/api/local-projects/automation-imported/settings')
        assert state.json()['connections'][0]['status'] == 'configured'
        assert 'synthetic-private-value' not in state.text
    exported = client.post('/api/local-projects/automation-imported/export')
    with zipfile.ZipFile(io.BytesIO(exported.content)) as zip:
        data = json.loads(zip.read(settings.FILENAME))
        assert data['connections']['api'] == {'kind': 'raw', 'secret_ref': 'local/automation-imported/api'}
        assert all(b'synthetic-private-value' not in zip.read(name) for name in zip.namelist())
    assert all('synthetic-private-value' not in path.read_text() for path in (home / 'autostation-projects/automation-imported').rglob('*') if path.is_file())


def test_credential_rotation_delete_and_optimistic_digest(local, vault):
    client, _ = local
    project = imported(client)
    response = save(client, project)
    assert save(client, project).status_code == 409
    current = response.json()
    rotated = save(client, current, value='synthetic-rotated-value')
    assert rotated.status_code == 200
    assert vault.data['AUTOMAGIX/cred/local/automation-imported/api'] == 'synthetic-rotated-value'
    response = client.request('DELETE', '/api/local-projects/automation-imported/connections/api', json={'digest': rotated.json()['digest']})
    assert response.status_code == 200 and not response.json()['connections'] and not vault.data


def test_username_password_uses_existing_runtime_credential_format(local, vault):
    client, _ = local
    project = imported(client)
    response = client.put('/api/local-projects/automation-imported/connections/portal', json={
        'digest': project['digest'], 'kind': 'username-password', 'username': 'synthetic-user', 'password': 'synthetic-pass'})
    assert response.status_code == 200
    from wrapper_core.activities.credentials import parse_credential
    value = parse_credential(vault.data['AUTOMAGIX/cred/local/automation-imported/portal'])
    assert value.username == 'synthetic-user' and value.password == 'synthetic-pass'
    assert 'synthetic-user' not in response.text and 'synthetic-pass' not in response.text


def test_native_failure_is_redacted_and_reference_retained_for_retry(local, vault, monkeypatch):
    client, home = local
    project = imported(client)
    def fail(*args):
        raise RuntimeError('Backend mentioned synthetic-private-value')
    monkeypatch.setattr(vault, 'credman_write', fail)
    response = save(client, project)
    assert response.status_code == 503 and 'synthetic-private-value' not in response.text
    state = client.get('/api/local-projects/automation-imported/settings').json()
    assert state['connections'][0]['status'] == 'needs_setup'
    assert json.loads((home / 'autostation-projects/automation-imported' / settings.FILENAME).read_text())['connections']


@pytest.mark.parametrize('parameters', [{'password': 'bad'}, {'api_token': 'bad'}, {'value': {}},
                                       {'endpoint': 'https://user:pass@example.com/'}, {'endpoint': 'https://example.com/?token=bad'}])
def test_secret_like_and_non_scalar_parameters_refused(local, vault, parameters):
    client, _ = local
    project = imported(client)
    response = client.put('/api/local-projects/automation-imported/parameters', json={'digest': project['digest'], 'parameters': parameters})
    assert response.status_code == 422 and not vault.calls


def test_non_secret_parameters_persist_and_export(local, vault):
    client, _ = local
    project = imported(client)
    response = client.put('/api/local-projects/automation-imported/parameters', json={'digest': project['digest'], 'parameters': {'batch': 'daily', 'limit': 5, 'dry_run': True}})
    assert response.status_code == 200
    assert response.json()['parameters']['limit'] == 5 and not vault.calls
    assert client.get('/api/local-projects/automation-imported/settings').json()['parameters']['batch'] == 'daily'


def test_import_and_editor_cannot_embed_values_or_cross_project_vault_references(local, vault):
    client, _ = local
    data = {'schema_version': 1, 'connections': {'api': {'kind': 'raw', 'secret_ref': 'local/automation-other/api'}}, 'parameters': {}}
    result = client.post('/api/local-projects/import', json={'archive_base64': archive({**FILES, settings.FILENAME: json.dumps(data)})})
    assert result.status_code == 422 and not vault.calls
    data['connections']['api']['secret_ref'] = 'local/automation-imported/api'
    data['connections']['api']['value'] = 'not-allowed'
    result = client.post('/api/local-projects/import', json={'archive_base64': archive({**FILES, settings.FILENAME: json.dumps(data)})})
    assert result.status_code == 422 and not vault.calls


def test_local_boundary_applies_before_any_vault_operation(local, vault):
    client, _ = local
    project = imported(client)
    response = client.put('/api/local-projects/automation-imported/connections/api', json={
        'digest': project['digest'], 'kind': 'raw', 'value': 'synthetic-private-value'}, headers={'Origin': 'https://evil.example'})
    assert response.status_code == 403 and not vault.calls


def test_handoff_returns_commands_only_with_safe_quoting(local, vault):
    client, home = local
    project = imported(client)
    repo = home / "existing repo's checkout"
    (repo / '.git').mkdir(parents=True)
    response = client.post('/api/local-projects/automation-imported/handoff', json={
        'repository': 'owner/AutoStation', 'checkout': str(repo), 'branch': 'codex/automation-review', 'digest': project['digest']})
    assert response.status_code == 200, response.text
    commands = response.json()
    assert 'gh pr create --draft' in commands['bash'] and 'git -C' in commands['powershell']
    import shlex
    assert shlex.split(commands['bash'].splitlines()[1])[2] == str(repo)
    assert "existing repo''s checkout" in commands['powershell']
    assert not (repo / 'components').exists() and not vault.calls
    assert settings.FILENAME not in commands['files']


def test_handoff_rejects_stale_source_and_unsafe_inputs(local, vault):
    client, home = local
    project = imported(client)
    repo = home / 'repo'; (repo / '.git').mkdir(parents=True)
    body = {'repository': 'owner/repo', 'checkout': str(repo), 'branch': 'codex/safe-branch', 'digest': 'stale'}
    assert client.post('/api/local-projects/automation-imported/handoff', json=body).status_code == 409
    body['digest'] = project['digest']; body['repository'] = 'owner/repo; send'
    assert client.post('/api/local-projects/automation-imported/handoff', json=body).status_code == 422
    assert not (repo / 'components').exists()


def test_invalid_body_never_echoes_submitted_credential(local, vault):
    client, _ = local
    imported(client)
    response = client.put('/api/local-projects/automation-imported/connections/api', json=[{'value': 'synthetic-private-value'}])
    assert response.status_code == 422 and 'synthetic-private-value' not in response.text
    assert not vault.calls


def test_installed_enrollment_is_prepare_only_and_explains_profile_scope(local, vault):
    client, _ = local
    current = save(client, imported(client)).json()
    assert 'installed automation' in current['scope_notice']
    before = list(vault.calls)
    response = client.post('/api/local-projects/automation-imported/connections/api/enrollment', json={'digest': current['digest']})
    assert response.status_code == 200
    assert '--module wrapper_core secrets credman-set' in response.json()['macos_bash']
    assert 'AUTOMAGIX_HOME' in response.json()['windows_powershell']
    assert 'synthetic-private-value' not in response.text
    assert vault.calls == before


def test_native_delete_failure_preserves_reference_and_redacts_backend(local, vault, monkeypatch):
    client, _ = local
    current = save(client, imported(client)).json()
    def fail(target):
        raise RuntimeError('Backend included synthetic-private-value')
    monkeypatch.setattr(vault, 'credman_delete', fail)
    response = client.request('DELETE', '/api/local-projects/automation-imported/connections/api', json={'digest': current['digest']})
    assert response.status_code == 503 and 'synthetic-private-value' not in response.text
    assert client.get('/api/local-projects/automation-imported/settings').json()['connections']
