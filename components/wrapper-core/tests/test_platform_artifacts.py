"""Never update a native Mac installation with a legacy Windows Node archive."""
import os
import pytest
from wrapper_core import selfheal


@pytest.mark.parametrize('platform',['macos-arm64','macos-x64'])
def test_mac_rejects_legacy_framework_before_download(paths,monkeypatch,platform):
    monkeypatch.setattr(selfheal,'runtime_platform',lambda:platform)
    monkeypatch.setattr(selfheal,'download_and_stage',lambda *args:pytest.fail('must not download legacy Windows runtime'))
    with pytest.raises(selfheal.HealError,match='native macOS artifact'):
        selfheal.install_component(paths,'execution-framework','1.0.0',{'url':'windows.zip','sha256':'a'*64},'/registry',None)
    assert not list(paths.framework.iterdir())


def test_matching_variant_selected_and_executable_restored(paths,monkeypatch):
    monkeypatch.setattr(selfheal,'runtime_platform',lambda:'macos-arm64')
    seen=[]
    def download(url,digest,destination,*args):
        seen.append((url,digest))
        (destination/'node').mkdir(parents=True)
        (destination/'node'/'node').write_bytes(b'native-node-test-fixture')
    monkeypatch.setattr(selfheal,'download_and_stage',download)
    record={'url':'windows.zip','sha256':'a'*64,'platform_artifacts':{'macos-arm64':{'url':'mac.zip','sha256':'b'*64}}}
    selfheal.install_component(paths,'execution-framework','1.0.0',record,'/registry',None)
    assert seen==[('/registry/mac.zip','b'*64)]
    if os.name != 'nt':
        assert (paths.framework/'node'/'node').stat().st_mode & 0o111
    assert selfheal.installed_component_version(paths,'execution-framework')=='1.0.0'


def test_missing_or_corrupt_variant_never_falls_back(monkeypatch):
    monkeypatch.setattr(selfheal,'runtime_platform',lambda:'macos-arm64')
    for variants in ({'macos-x64':{'url':'intel.zip','sha256':'a'*64}}, {'macos-arm64':{'url':'native.zip','sha256':'bad'}}):
        with pytest.raises(selfheal.HealError):
            selfheal.component_artifact('execution-framework',{'url':'windows.zip','sha256':'a'*64,'platform_artifacts':variants})


def test_windows_legacy_and_python_component_stay_compatible(monkeypatch):
    monkeypatch.setattr(selfheal,'runtime_platform',lambda:'windows-x64')
    legacy={'url':'windows.zip','sha256':'a'*64}
    assert selfheal.component_artifact('execution-framework',legacy)==legacy
    monkeypatch.setattr(selfheal,'runtime_platform',lambda:'macos-arm64')
    assert selfheal.component_artifact('wrapper-core',legacy)==legacy


@pytest.mark.parametrize('platform,declared', [('macos-arm64', None), ('macos-arm64', ['windows']), ('windows-x64', ['macos'])])
def test_incompatible_automation_update_retains_installed_payload(paths, monkeypatch, platform, declared):
    from wrapper_core import miniyaml
    monkeypatch.setattr(selfheal, 'runtime_platform', lambda: platform)
    current = paths.automation_dir('automation-native')
    current.mkdir(parents=True)
    (current / 'main.py').write_text('existing working payload')
    def download(url, digest, destination, *args):
        destination.mkdir(parents=True)
        descriptor = {'name':'automation-native', 'runtime':'python', 'entrypoint':'main.py'}
        if declared is not None:
            descriptor['platforms'] = declared
        (destination / 'automation.yaml').write_text(miniyaml.dumps(descriptor))
        (destination / 'main.py').write_text('incompatible replacement')
    monkeypatch.setattr(selfheal, 'download_and_stage', download)
    with pytest.raises(selfheal.HealError, match='support'):
        selfheal.install_automation(paths, 'automation-native', '1.0.0', {'url':'payload.zip','sha256':'a'*64}, '/registry', None)
    assert (current / 'main.py').read_text() == 'existing working payload'
    assert not current.with_name('automation-native.staging').exists()
