from automation_studio.sessions import SessionStore
from automation_studio.chain import DesignSession, StepName
from automation_studio.context import StudioContext


def test_session_restart_and_delete(tmp_path):
    path = tmp_path / 'sessions.db'
    session = DesignSession.start('build it', StudioContext('context', ['api']))
    session.add_clarification('daily')
    session.record(StepName.GOAL, {'name': 'example'})
    SessionStore(path)[session.session_id] = session
    restored = SessionStore(path).get(session.session_id)
    assert restored.goal == session.goal
    assert restored.ctx.text == 'context'
    assert restored.clarifications == ['daily']
    assert restored.result(StepName.GOAL) == {'name': 'example'}
    SessionStore(path).pop(session.session_id)
    assert SessionStore(path).get(session.session_id) is None


def test_restored_context_rebuilds_from_current_trusted_platform(tmp_path, monkeypatch):
    from automation_studio import context
    session = DesignSession.start('Restored goal', StudioContext('', ['restored-checkpoint-context-requires-refresh']))
    session.clarifications = ['Retained business clarification']
    store = SessionStore(tmp_path / 'sessions.db'); store[session.session_id] = session
    monkeypatch.setattr(context, 'build_studio_context', lambda: StudioContext('trusted current API', ['api']))
    refreshed = store.get(session.session_id)
    assert refreshed.ctx.text == 'trusted current API' and refreshed.clarifications == session.clarifications
    assert store.get(session.session_id).ctx.sources == ['api']
