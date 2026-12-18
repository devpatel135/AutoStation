"""Real local companion HTTP boundary tests, with no writes outside tmp_path."""
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from automation_studio import server
from automation_studio.chain import DesignSession, StepName
from automation_studio.context import StudioContext
from automation_studio.scaffold import ScaffoldResult
from automation_studio.sessions import SessionStore

PROJECT = {'name': 'automation-local', 'owner': 'team@example.com', 'description': 'Local project', 'classification': 'internal'}


@pytest.fixture
def local(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    monkeypatch.setattr(server, '_sessions', SessionStore(tmp_path / 'sessions.db'))
    monkeypatch.setattr(server, '_ctx_cache', StudioContext('API', ['api']))
    calls = []
    def scaffold(project, base, **kwargs):
        calls.append((project, base, kwargs))
        return ScaffoldResult(True, base / project['name'], 'Generated')
    monkeypatch.setattr(server, 'scaffold_from_contract', scaffold)
    with TestClient(server.app, base_url='http://127.0.0.1', headers={'X-AutoStation-Local': '1'}) as client:
        yield client, home, calls


def session(client):
    response = client.post('/api/sessions', json={'goal': 'Create an automation'})
    assert response.status_code == 200, response.text
    return response.json()['session_id']


def contract(client):
    identity = session(client)
    saved = server._sessions.get(identity)
    saved.record(StepName.CONTRACT, {'project_yaml': PROJECT, 'automation_yaml_additions': {}})
    server._sessions[identity] = saved
    return identity


def test_mutation_requires_local_request_header(local):
    client, _, calls = local
    response = client.post('/api/sessions', json={'goal': 'Write files'}, headers={'X-AutoStation-Local': ''})
    assert response.status_code == 403
    assert calls == []
    assert session(client)


@pytest.mark.parametrize('headers', [{'Origin': 'https://evil.example'}, {'Host': 'evil.example'},
                                     {'Host': '127.0.0.1.evil.example'}, {'Origin': 'http://localhost'}])
def test_cross_origin_and_rebinding_requests_are_denied(local, headers):
    client, _, _ = local
    assert client.post('/api/sessions', json={'goal': 'Write files'}, headers=headers).status_code == 403


def test_same_origin_requests_work_and_sessions_persist(local):
    client, _, _ = local
    identity = session(client)
    assert client.post(f'/api/sessions/{identity}/clarify', json={'text': 'Daily'}, headers={'Origin': 'http://127.0.0.1'}).status_code == 200
    store = SessionStore(server._sessions.path)
    assert store.get(identity).clarifications == ['Daily']
    assert client.get(f'/api/sessions/{identity}').headers['Cache-Control'] == 'no-store'


def test_root_reuses_generated_site_and_wizard_stays_available(local, tmp_path, monkeypatch):
    client, _, _ = local
    site = tmp_path / 'site'
    site.mkdir()
    (site / 'index.html').write_text('<html>Existing Pages shell</html>')
    monkeypatch.setenv('AUTOSTATION_SITE_DIR', str(site))
    assert 'Existing Pages shell' in client.get('/').text
    assert 'Existing Pages shell' not in client.get('/studio').text
    assert client.get('/studio').status_code == 200


@pytest.mark.parametrize('path', ['../outside', '/outside', 'C:\\outside', 'folder/../../escape', '\\\\server\\share'])
def test_scaffold_paths_cannot_escape_home(local, path):
    client, _, calls = local
    identity = contract(client)
    response = client.post(f'/api/sessions/{identity}/scaffold', json={'out_dir': path})
    assert response.status_code in (400, 422)
    assert calls == []


def test_scaffold_rejects_symlink_escape(local, tmp_path):
    client, home, calls = local
    outside = tmp_path / 'outside'
    outside.mkdir()
    try:
        (home / 'link').symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip('Symlinks unavailable')
    identity = contract(client)
    assert client.post(f'/api/sessions/{identity}/scaffold', json={'out_dir': 'link/project'}).status_code == 400
    assert calls == []


def test_scaffold_defaults_to_verification_and_uses_home_subfolder(local):
    client, home, calls = local
    identity = contract(client)
    result = client.post(f'/api/sessions/{identity}/scaffold', json={'out_dir': 'projects'})
    assert result.status_code == 200 and result.json()['success']
    assert calls[0][1] == home / 'projects'
    assert calls[0][2]['no_verify'] is False
    assert client.post(f'/api/sessions/{identity}/scaffold', json={'no_verify': 'false'}).status_code == 422


def test_websocket_rejects_foreign_origin_before_running_llm(local):
    client, _, _ = local
    identity = session(client)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f'/ws/{identity}/goal_refinement', headers={'Origin': 'https://evil.example'}):
            pass


def test_deterministic_project_template_endpoint(local):
    client, home, calls = local
    response = client.post('/api/projects', json={'project_yaml': PROJECT, 'out_dir': 'projects', 'no_verify': False})
    assert response.status_code == 200, response.text
    assert response.json()['success']
    assert calls[0][0] == PROJECT and calls[0][1] == home / 'projects'
    assert calls[0][2]['no_verify'] is False


def test_health_reports_local_authoring_without_response_validation_error(local):
    client, _, _ = local
    response = client.get('/health')
    assert response.status_code == 200
    assert response.json()['local_authoring'] is True


def test_generated_site_assets_are_served_when_configured_before_start(tmp_path):
    # A separate process models real application startup without reloading global test state.
    import os
    import subprocess
    import sys
    site = tmp_path / 'site'
    (site / 'assets').mkdir(parents=True)
    (site / 'index.html').write_text('<html>Existing Pages shell</html>')
    (site / 'assets' / 'app.js').write_text('/* existing router */')
    env = dict(os.environ, AUTOSTATION_SITE_DIR=str(site), AUTOSTATION_STUDIO_DB=str(tmp_path / 'sessions.db'))
    studio_dir = Path(__file__).resolve().parents[1]
    wrapper_dir = studio_dir.parent / 'wrapper-core'
    env['PYTHONPATH'] = os.pathsep.join((str(studio_dir), str(wrapper_dir)))
    script = '''from automation_studio.server import app
from fastapi.testclient import TestClient
with TestClient(app,base_url="http://127.0.0.1") as client:
    assert "Existing Pages shell" in client.get("/").text
    assert "existing router" in client.get("/assets/app.js").text
    assert client.get("/studio").status_code == 200
    assert client.get("/health").json()["local_authoring"] is True
'''
    result = subprocess.run([sys.executable, '-c', script], env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
