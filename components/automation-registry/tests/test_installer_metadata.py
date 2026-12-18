import copy
import pytest
from registry import checks


def metadata(manifest):
    record = {'version': '1.0.0', 'url': 'https://example.com/automation.dmg', 'sha256': 'a' * 64,
              'signed': True, 'verified': True, 'size': 120000,
              'qualification_evidence': 'https://example.com/qualification.json'}
    manifest['automations']['auto-a']['installers'] = {'macos': {'arm64': record}}
    return record


def test_valid_installer_metadata_and_legacy_absence_validate(manifest):
    assert checks.validate_all(manifest).ok
    metadata(manifest)
    report = checks.validate_all(manifest)
    assert report.ok, report.errors
    assert not any('installers' in warning for warning in report.warnings)


@pytest.mark.parametrize('change', [
    {'url': 'javascript:alert(1)'}, {'url': 'https://example.com/automation.exe'},
    {'url': 'https://' + 'user:secret' + '@example.com/automation.dmg'}, {'url': 'https://example.com/../automation.dmg'},
    {'url': 'https://example.com/automation.dmg\n'}, {'url': 'http://example.com/automation.dmg'},
    {'url': 'https://example.com/automation.dmg#<script>'}, {'version': '9.9.9'},
    {'sha256': '0' * 64}, {'signed': 'true'}, {'verified': 1}, {'size': True},
    {'qualification_evidence': 'javascript:alert(1)'}, {'qualification_evidence': ''},
])
def test_bad_installer_records_are_rejected(manifest, change):
    record = metadata(manifest)
    record.update(change)
    assert checks.validate_all(manifest).errors


def test_verified_flag_requires_actual_evidence(manifest):
    record = metadata(manifest)
    del record['qualification_evidence']
    assert any('qualification evidence' in error for error in checks.validate_all(manifest).errors)
    record['verified'] = False
    assert checks.validate_all(manifest).ok


@pytest.mark.parametrize('installers', [{'linux': {'x64': {}}}, {'windows': {'arm64': {}}}, {'macos': []}, {}])
def test_only_supported_installer_os_architecture_pairs_validate(manifest, installers):
    manifest['automations']['auto-a']['installers'] = installers
    assert checks.validate_all(manifest).errors
