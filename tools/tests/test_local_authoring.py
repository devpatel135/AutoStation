"""Bounded local editor appears in the existing generated Fleet authoring view."""
import json
import re
from pathlib import Path
from test_site import demo_site, repo_manifest, _default_manifest


def test_final_pages_shell_embeds_local_editor_without_a_second_app(demo_site):
    site, _ = demo_site
    fleet = json.loads((site / 'views/fleet.json').read_text())['']
    for control in ('authoring-import-file', 'authoring-import', 'authoring-project-refresh',
                    'authoring-project', 'authoring-project-file', 'authoring-project-source',
                    'authoring-project-save', 'authoring-project-export'):
        assert f'id="{control}"' in fleet
    assert '~/autostation-projects' in fleet
    assert 'Import never runs code or installs dependencies' in fleet
    shell = (site / 'index.html').read_text()
    assert shell.count('id="tabs"') == 1
    javascript = (site / 'assets/views.js').read_text()
    assert '/api/local-projects/import' in javascript
    assert "'X-AutoStation-Local': '1'" in javascript
    assert "digest:project.digest" in javascript
    assert "el('project-source').value" in javascript
    assert 'Save local edits before exporting' in javascript


def test_final_authoring_view_has_reference_only_settings_and_manual_handoff(demo_site):
    site, _ = demo_site
    fleet = json.loads((site / 'views/fleet.json').read_text())['']
    for key in ('connection-alias', 'connection-value', 'connection-password', 'connections',
                'parameters', 'parameters-save', 'connection-enroll', 'handoff-prepare', 'handoff-output'):
        assert 'id="authoring-' + key + '"' in fleet
    javascript = (site / 'assets/views.js').read_text()
    assert "el('connection-value').value = ''" in javascript
    assert "el('connection-password').value = ''" in javascript
    assert '/enrollment' in javascript and '/handoff' in javascript
    assert 'Current profile:' in javascript
    assert 'settings or preparing handoff' in javascript


def test_existing_shell_has_passive_assets_explicit_recorder_and_lifecycle(demo_site):
    site,_=demo_site
    fleet=json.loads((site/'views/fleet.json').read_text())['']
    for control in ('record-start','record-confirm','record-channel','execute-start','execute-confirm','job-refresh','job-cancel','project-assets','import-digest'):
        assert 'id="authoring-'+control+'"' in fleet
    assert 'not an OS sandbox' in fleet and 'not simultaneous editing' in fleet
    javascript=(site/'assets/views.js').read_text()
    assert '/api/authoring/record' in javascript and '/execute' in javascript
    assert 'confirmed:true,digest:project.digest' in javascript
    assert 'expected_sha256' in javascript
