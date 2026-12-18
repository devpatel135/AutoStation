#!/usr/bin/env python3
"""Build the macOS installer for ONE existing automation; NSIS remains unchanged.

Uses the same JSON Config as build_installer.py. No shared secrets are embedded.
A Node automation requires an independently hash-approved native framework tree.
Draft builds remain unqualified; production builds require signing/notarization.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'tools'))
import build_installer as bi
import native_bundle as desktop


def stage(config, destination, framework_dir=None, framework_sha256=None):
    if platform.system() != 'Darwin':
        raise bi.BuildError('macOS installers must be built on macOS')
    _, arch = desktop.target()
    destination = Path(destination)
    if destination.exists():
        raise bi.BuildError('Staging destination must not already exist')
    destination.mkdir(parents=True)
    for field in ('automation_zip', 'wrapper_core_zip'):
        if not getattr(config, field):
            raise bi.BuildError(field + ' is required')
    wrapper = bi._resolve(config, config.wrapper_core_zip)
    payload = bi._resolve(config, config.automation_zip)
    bi.safe_extract(wrapper, destination / 'wrapper-core')
    bi.safe_extract(payload, destination / 'inspect-payload')
    sys.path.insert(0, str(destination / 'wrapper-core'))
    from wrapper_core import miniyaml
    descriptor = miniyaml.load(destination / 'inspect-payload/automation.yaml')
    if descriptor.get('name') != config.automation or str(descriptor.get('version')) != config.version:
        raise bi.BuildError('Automation package identity/version differs from installer config')
    if not isinstance(descriptor.get('platforms'), list) or 'macos' not in descriptor['platforms']:
        raise bi.BuildError('Automation must explicitly declare macos support before a Mac installer is built')
    if descriptor.get('runtime', 'python') not in {'python', 'node'}:
        raise bi.BuildError('macOS installer supports Python and Node payloads only')
    native = None
    if framework_dir:
        native = desktop.stage_framework(framework_dir, framework_sha256,
            destination / 'execution-framework', 'macos', arch)
    elif descriptor.get('runtime') == 'node':
        raise bi.BuildError('Node automation requires --framework-dir and trusted --framework-sha256')
    elif framework_sha256:
        raise bi.BuildError('Framework digest requires a framework directory')
    wrapper_version = (destination / 'wrapper-core/VERSION').read_text().strip()
    if not (destination / 'wrapper-core/wrapper_core/macos.py').is_file():
        raise bi.BuildError('wrapper-core package lacks the native macOS scheduler')
    shutil.copy2(payload, destination / 'payload.zip')
    manifest = {'automation': config.automation, 'version': config.version, 'ring': config.ring,
                'registry_url': config.registry_url, 'registry_pubkeys': config.registry_pubkeys.split(',') if config.registry_pubkeys else [],
                'payload_sha256': hashlib.sha256(payload.read_bytes()).hexdigest(), 'arch': arch,
                'wrapper_version': wrapper_version,
                'framework_version': json.loads((destination / 'execution-framework/package.json').read_text())['version'] if native else None}
    (destination / 'automation-install.json').write_text(json.dumps(manifest, indent=2) + '\n')
    shutil.rmtree(destination / 'inspect-payload')
    return manifest


def build(config, out, framework_dir=None, framework_sha256=None, production=False, render_only=False):
    out = Path(out).resolve()
    if production and not all(os.environ.get(k) for k in ('MAC_SIGN_IDENTITY', 'MAC_NOTARY_PROFILE')):
        raise bi.BuildError('Production macOS signing identity and notary profile are required')
    if production and not config.registry_pubkeys:
        raise bi.BuildError('Production macOS installers require a pinned registry signing public key')
    manifest = stage(config, out / 'stage', framework_dir, framework_sha256)
    if render_only:
        return manifest
    stage_dir = out / 'stage'
    cmd = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--windowed', '--onedir',
           '--name', config.automation, '--distpath', str(out / 'app'), '--workpath', str(out / 'work'), '--specpath', str(out / 'spec'),
           '--osx-bundle-identifier', 'com.autostation.' + config.automation,
           '--paths', str(stage_dir / 'wrapper-core'), '--collect-all', 'wrapper_core', '--collect-all', 'keyring', '--collect-all', 'tzdata', '--collect-all', 'truststore',
           '--hidden-import', 'keyring.backends.macOS', '--hidden-import', 'wrapper_core.macos',
           '--add-data', f'{stage_dir / "wrapper-core"}:wrapper-core',
           '--add-data', f'{stage_dir / "payload.zip"}:.', '--add-data', f'{stage_dir / "automation-install.json"}:.']
    if framework_dir:
        cmd += ['--add-data', f'{stage_dir / "execution-framework"}:execution-framework',
                '--add-binary', f'{stage_dir / "execution-framework/node/node"}:execution-framework/node']
    if production:
        cmd += ['--codesign-identity', os.environ['MAC_SIGN_IDENTITY']]
    cmd += [str(HERE.parent / 'macos/automation_entry.py')]
    desktop.run(cmd)
    app = out / 'app' / (config.automation + '.app')
    if production:
        desktop.run(['codesign', '--verify', '--deep', '--strict', app])
        archive = out / 'notary.zip'
        desktop.run(['ditto', '-c', '-k', '--keepParent', app, archive])
        desktop.run(['xcrun', 'notarytool', 'submit', archive, '--keychain-profile', os.environ['MAC_NOTARY_PROFILE'], '--wait'])
        desktop.run(['xcrun', 'stapler', 'staple', app])
    artifact = out / f'{config.automation}-{config.version}-macos-{manifest["arch"]}.dmg'
    desktop.run(['hdiutil', 'create', '-volname', config.automation, '-srcfolder', app.parent, '-ov', '-format', 'UDZO', artifact])
    if production:
        desktop.run(['codesign', '--sign', os.environ['MAC_SIGN_IDENTITY'], artifact])
    sha = hashlib.sha256(artifact.read_bytes()).hexdigest()
    # Rolling Releases must not overwrite an already-qualified Mac installer when
    # only shared runtime/build inputs change without a payload version change.
    immutable = artifact.with_name(f'{config.automation}-{config.version}-macos-{manifest["arch"]}-{sha}.dmg')
    artifact.rename(immutable)
    artifact = immutable
    artifact.with_suffix('.dmg.sha256').write_text(f'{sha}  {artifact.name}\n')
    metadata = {'automation': config.automation, 'version': config.version, 'os': 'macos', 'arch': manifest['arch'],
                'filename': artifact.name, 'sha256': sha, 'size': artifact.stat().st_size, 'signed': production,
                'verified': False, 'qualification': 'Requires real per-automation install, launchd, run, upgrade and uninstall acceptance'}
    artifact.with_suffix('.dmg.json').write_text(json.dumps(metadata, indent=2) + '\n')
    return metadata


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--framework-dir', type=Path)
    p.add_argument('--framework-sha256')
    p.add_argument('--production', action='store_true')
    p.add_argument('--render-only', action='store_true')
    a = p.parse_args()
    print(json.dumps(build(bi.load_config(a.config), a.out, a.framework_dir, a.framework_sha256, a.production, a.render_only), indent=2))


if __name__ == '__main__':
    main()
