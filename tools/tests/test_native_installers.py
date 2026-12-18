"""Cross-platform artifact targeting and fail-closed download rendering."""
import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tools/site'))
sys.path.insert(0, str(ROOT / 'components/automation-registry'))
import native_bundle as desktop
from site_install import desktop_install_menu


def test_target_matrix():
    assert desktop.target('Darwin', 'arm64') == ('macos', 'arm64')
    assert desktop.target('Darwin', 'x86_64') == ('macos', 'x64')
    assert desktop.target('Windows', 'AMD64') == ('windows', 'x64')
    with pytest.raises(ValueError):
        desktop.target('Linux', 'x86_64')
    with pytest.raises(ValueError):
        desktop.target('Windows', 'ARM64')


def test_missing_qualified_artifacts_do_not_generate_download_urls():
    html = desktop_install_menu()
    assert 'Windows' in html and 'macOS' in html and '<svg' in html
    assert 'href=' not in html
    assert '<summary' in html


@pytest.mark.parametrize('patch', [
    {'verified': False}, {'signed': False}, {'sha256': 'bogus'},
    {'url': 'javascript:alert(1)'}, {'url': 'https://u:p@example.com/app.dmg'}, {'arch': '../evil'},
])
def test_untrusted_release_metadata_has_no_link(patch):
    record = dict(os='macos', arch='arm64', verified=True, signed=True,
                  sha256='a' * 64, url='https://example.com/app.dmg', version='1.0.0')
    record.update(patch)
    assert 'href=' not in desktop_install_menu([record])


def test_qualified_artifact_includes_digest_and_manual_os_choice():
    html = desktop_install_menu([dict(os='macos', arch='arm64', verified=True, signed=True,
        sha256='a' * 64, url='https://example.com/app.dmg', version='1.0.0')])
    assert 'href="https://example.com/app.dmg"' in html
    assert 'a' * 64 in html
    assert 'Windows' in html
















@pytest.fixture
def browser_tree(tmp_path):
    import json
    root = tmp_path / 'native-framework'
    root.mkdir()
    package = json.loads((ROOT / 'components/execution-framework/package.json').read_text())
    (root / 'package.json').write_text(json.dumps(package))
    (root / 'index.js').write_text('module.exports = {}')
    (root / 'lib').mkdir()
    (root / 'lib/wrapper.js').write_text('module.exports = {}')
    pw = root / 'node_modules/playwright-core'
    pw.mkdir(parents=True)
    (pw / 'package.json').write_text(json.dumps({'version': package['dependencies']['playwright-core']}))
    (pw / 'index.js').write_text('module.exports = {}')
    (root / 'node').mkdir()
    (root / 'node/node').write_bytes(b'fake native node')
    (root / 'node/node').chmod(0o755)
    return root


def test_native_framework_checksum_and_target_are_checked(browser_tree, tmp_path):
    from types import SimpleNamespace
    import json
    def runner(argv, **kwargs):
        assert argv[1] == '-p'
        assert kwargs['check'] and kwargs['timeout'] == 20
        return SimpleNamespace(stdout=json.dumps({'platform': 'darwin', 'arch': 'arm64', 'version': 'v20.19.0'}))
    expected = desktop.framework_tree_digest(browser_tree)
    info = desktop.stage_framework(browser_tree, expected, tmp_path / 'staged', 'macos', 'arm64', runner)
    assert info['sha256'] == expected
    assert (tmp_path / 'staged/node/node').is_file()
    assert info['playwright_version'] == '1.48.2'
    with pytest.raises(ValueError, match='SHA256 mismatch'):
        desktop.stage_framework(browser_tree, '0' * 64, tmp_path / 'bad', 'macos', 'arm64', runner)
    with pytest.raises(ValueError, match='architecture mismatch'):
        desktop.stage_framework(browser_tree, expected, tmp_path / 'wrong-cpu', 'macos', 'x64', runner)


def test_framework_rejects_symlinks_and_secret_files(browser_tree):
    (browser_tree / '.env').write_text('secret')
    with pytest.raises(ValueError, match='secret-looking'):
        desktop.framework_tree_digest(browser_tree)
    (browser_tree / '.env').unlink()
    try:
        (browser_tree / 'link').symlink_to(browser_tree / 'index.js')
    except OSError:
        pytest.skip('Symlink creation unavailable on this host')
    with pytest.raises(ValueError, match='symlinks'):
        desktop.framework_tree_digest(browser_tree)


def test_framework_rejects_wrong_playwright_pin_before_execution(browser_tree, tmp_path):
    import json
    path = browser_tree / 'node_modules/playwright-core/package.json'
    path.write_text(json.dumps({'version': '99.0.0'}))
    with pytest.raises(ValueError, match='exact pinned version'):
        desktop.stage_framework(browser_tree, desktop.framework_tree_digest(browser_tree), tmp_path / 'bad',
            'macos', 'arm64', lambda *a, **kw: pytest.fail('Invalid dependencies must not execute'))




def test_final_pages_shell_keeps_theme_and_includes_native_install_and_authoring(tmp_path):
    import json
    import build_site
    build_site.build(tmp_path / 'site', repo=ROOT)
    out = tmp_path / 'site'
    shell = (out / 'index.html').read_text()
    fleet = json.loads((out / 'views/fleet.json').read_text())['']
    install = json.loads((out / 'views/install.json').read_text())['']
    assert all(f'data-tab="{tab}"' in shell for tab in ('home', 'install', 'fleet', 'docs'))
    assert 'data-tab="studio"' not in shell
    assert 'studio-authoring' in fleet and 'authoring-start' in fleet and 'authoring-template' in fleet
    assert 'Install automation-' in install and 'macOS' in install and '<svg' in install
    assert 'AS.hook(\'fleet\'' in (out / 'assets/views.js').read_text()
    assert 'X-AutoStation-Local' in (out / 'assets/views.js').read_text()




def test_existing_automation_download_menu_keeps_windows_and_gates_mac():
    from site_install import automation_install_menu
    from site_common import SiteConfig
    cfg = SiteConfig()
    entry = {'versions': {'1.0.0': {}}, 'rings': {'dev': '1.0.0'}, 'installers': {'macos': {'arm64': {'version': '1.0.0', 'url': 'https://example.com/automation-test.dmg', 'sha256': 'a' * 64, 'signed': True, 'verified': True}}}}
    html = automation_install_menu('automation-test', entry, cfg)
    assert 'automation-test-setup.exe' in html
    assert 'development build' in html
    assert 'https://example.com/automation-test.dmg' in html
    entry['installers']['macos']['arm64']['verified'] = False
    assert 'https://example.com/automation-test.dmg' not in automation_install_menu('automation-test', entry, cfg)


def test_existing_installer_pipeline_discovers_only_explicit_mac_automations(tmp_path):
    import json
    import os
    import subprocess
    from wrapper_core import miniyaml
    doc = miniyaml.load(ROOT / '.github/workflows/installer-dev.yml')
    script = doc['jobs']['prepare']['steps'][-1]['run']
    output = tmp_path / 'output'
    env = dict(os.environ, GITHUB_OUTPUT=str(output), SELECTED_AUTOMATION='', PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ.get('PATH', ''))
    result = subprocess.run(['bash', '-c', script], cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    values = dict(line.split('=', 1) for line in output.read_text().splitlines())
    assert 'automation-health-check' in json.loads(values['macos'])['automation']
    assert 'automation-certification-site' not in json.loads(values['macos'])['automation']
    output.unlink()
    env['SELECTED_AUTOMATION'] = 'automation-certification-site'
    result = subprocess.run(['bash', '-c', script], cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    values = dict(line.split('=', 1) for line in output.read_text().splitlines())
    assert values['has_macos'] == 'false'


def test_selected_installer_publication_cannot_delete_other_automation_assets(tmp_path):
    import os
    import subprocess
    script = (ROOT / '.github/workflows/installer-dev.yml').read_text()
    start = script.index('          KEEP=$(ls dist')
    end = script.index("          gh release view installers-latest --json assets --jq '.assets[].name'", start)
    cleanup = '\n'.join(line[10:] for line in script[start:end].splitlines())
    dist = tmp_path / 'dist'
    dist.mkdir()
    (dist / 'automation-certification-site-setup.exe').write_text('current')
    fake = '''gh() {
      if [ "$2" = view ]; then
        printf '%s\\n' automation-certification-site-setup.exe automation-certification-site-0.1.0-setup.exe automation-other-setup.exe automation-other-1.0.0-macos-arm64.dmg
      elif [ "$2" = delete-asset ]; then printf '%s\\n' "$4" >> deleted; fi
    }
    '''
    result = subprocess.run(['bash', '-c', fake + cleanup], cwd=tmp_path,
        env=dict(os.environ, AUTOMATION='automation-certification-site'), capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / 'deleted').read_text().splitlines() == ['automation-certification-site-0.1.0-setup.exe']


def test_unreleased_or_mac_only_automation_has_no_invented_windows_link():
    from site_common import SiteConfig
    from site_install import automation_install_menu
    cfg = SiteConfig()
    for entry in ({'versions':{},'rings':{}},
                  {'versions':{'1.0.0':{}},'rings':{'dev':'1.0.0'},'platforms':['macos']}):
        menu = automation_install_menu('automation-new', entry, cfg)
        assert 'automation-new-setup.exe' not in menu
        assert 'awaiting native qualification' in menu


def test_development_installer_defaults_to_dev_on_both_native_builds():
    from wrapper_core import miniyaml
    path = ROOT / '.github/workflows/installer-dev.yml'
    workflow = miniyaml.load(path)
    assert workflow['on']['workflow_dispatch']['inputs']['ring']['default'] == 'dev'
    windows_steps = workflow['jobs']['build']['steps']
    packaging = next(step['run'] for step in windows_steps if step.get('name', '').startswith('Package wrapper-core'))
    assert 'RING="${INPUT_RING:-dev}"' in packaging
    mac_steps = workflow['jobs']['macos']['steps']
    assert any("get('INPUT_RING') or 'dev'" in step.get('run', '') for step in mac_steps)
