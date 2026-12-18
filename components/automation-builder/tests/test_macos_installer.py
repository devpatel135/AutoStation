"""Per-automation Mac installer staging; no launchd, Keychain or signing mutations."""
import json
import sys
import zipfile
from pathlib import Path
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import build_macos_installer as mac


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setattr(mac.platform, 'system', lambda: 'Darwin')
    monkeypatch.setattr(mac.platform, 'machine', lambda: 'arm64')
    wrapper = tmp_path / 'wrapper.zip'
    with zipfile.ZipFile(wrapper, 'w') as z:
        z.writestr('VERSION', '0.7.0')
        z.writestr('wrapper_core/__init__.py', '')
        z.writestr('wrapper_core/macos.py', '# native scheduler')
    payload = tmp_path / 'payload.zip'
    with zipfile.ZipFile(payload, 'w') as z:
        z.writestr('automation.yaml', 'name: automation-test\nversion: 1.0.0\nruntime: python\nentrypoint: main.py\nplatforms: [windows, macos]\n')
        z.writestr('main.py', 'print("hello")\n')
    return mac.bi.load_config(dict(automation='automation-test', version='1.0.0', registry_url='https://example.com/registry/',
        log_remote='local', ring='dev', wrapper_core_zip=str(wrapper), automation_zip=str(payload)))


def test_mac_stage_preserves_existing_config_and_contains_no_shared_secrets(config, tmp_path):
    result = mac.stage(config, tmp_path / 'stage')
    assert result['automation'] == config.automation and result['version'] == config.version
    assert result['arch'] == 'arm64' and result['wrapper_version'] == '0.7.0'
    encoded = (tmp_path / 'stage/automation-install.json').read_text()
    assert 'logging_token' not in encoded and 'logging_key' not in encoded
    assert (tmp_path / 'stage/payload.zip').is_file()
    assert not (tmp_path / 'stage/inspect-payload').exists()


def test_mac_stage_rejects_wrong_payload_identity(config, tmp_path):
    config.automation = 'automation-another'
    with pytest.raises(mac.bi.BuildError, match='identity'):
        mac.stage(config, tmp_path / 'stage')


def test_mac_stage_requires_explicit_platform_support(config, tmp_path):
    with zipfile.ZipFile(config.automation_zip, 'w') as z:
        z.writestr('automation.yaml', 'name: automation-test\nversion: 1.0.0\nruntime: python\nplatforms: [windows]\n')
    with pytest.raises(mac.bi.BuildError, match='explicitly declare macos'):
        mac.stage(config, tmp_path / 'stage')


def test_mac_production_requires_signing_before_staging(config, tmp_path, monkeypatch):
    monkeypatch.delenv('MAC_SIGN_IDENTITY', raising=False)
    monkeypatch.delenv('MAC_NOTARY_PROFILE', raising=False)
    with pytest.raises(mac.bi.BuildError, match='signing'):
        mac.build(config, tmp_path / 'out', production=True)
    assert not (tmp_path / 'out').exists()


def test_mac_node_payload_requires_native_verified_framework(config, tmp_path):
    with zipfile.ZipFile(config.automation_zip, 'w') as z:
        z.writestr('automation.yaml', 'name: automation-test\nversion: 1.0.0\nruntime: node\nplatforms: [windows, macos]\n')
    with pytest.raises(mac.bi.BuildError, match='trusted --framework-sha256'):
        mac.stage(config, tmp_path / 'stage')


def test_production_requires_pinned_registry_trust_before_staging(config, tmp_path, monkeypatch):
    monkeypatch.setenv('MAC_SIGN_IDENTITY', 'release-identity')
    monkeypatch.setenv('MAC_NOTARY_PROFILE', 'release-notary')
    with pytest.raises(mac.bi.BuildError, match='pinned registry'):
        mac.build(config, tmp_path / 'out', production=True)
    assert not (tmp_path / 'out').exists()


def test_actual_per_automation_build_plan_emits_only_that_automation(config, tmp_path, monkeypatch):
    calls = []
    def tool(command):
        calls.append(list(map(str, command)))
        if str(command[0]) == 'hdiutil':
            Path(command[-1]).write_bytes(b'draft disk image')
    monkeypatch.setattr(mac.desktop, 'run', tool)
    result = mac.build(config, tmp_path / 'out')
    freeze = calls[0]
    assert freeze[freeze.index('--name') + 1] == config.automation
    assert freeze[-1].endswith('/macos/automation_entry.py')
    assert 'wrapper_core' in freeze and 'truststore' in freeze
    assert not any('automation_hub' in item for item in freeze)
    assert result['automation'] == config.automation
    assert result['filename'] == 'automation-test-1.0.0-macos-arm64-' + result['sha256'] + '.dmg'
    assert result['verified'] is False and result['signed'] is False
    sidecar = tmp_path / 'out' / (result['filename'] + '.json')
    assert json.loads(sidecar.read_text())['sha256'] == result['sha256']
