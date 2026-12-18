"""Frozen per-automation macOS installer/runtime entry; never starts a different product."""
from __future__ import annotations
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import uuid


def main():
    resources = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
    config = json.loads((resources / 'automation-install.json').read_text(encoding='utf-8'))
    name = config['automation']
    from wrapper_core.macos_bootstrap import configure_tls, activate_pending
    configure_tls()
    if '--self-test' in sys.argv:
        import hashlib
        import zipfile
        from wrapper_core import miniyaml
        from wrapper_core import macos  # ensure the native scheduler was bundled
        payload = resources / 'payload.zip'
        if hashlib.sha256(payload.read_bytes()).hexdigest() != config['payload_sha256']:
            raise RuntimeError('Bundled payload checksum mismatch')
        with zipfile.ZipFile(payload) as archive:
            descriptor = miniyaml.loads(archive.read('automation.yaml').decode('utf-8'))
        if descriptor.get('name') != name or str(descriptor.get('version')) != config['version']:
            raise RuntimeError('Bundled payload identity mismatch')
        if config.get('framework_version'):
            framework = resources / 'execution-framework'
            subprocess.run([str(framework / 'node/node'), '-e', 'require(process.argv[1])', str(framework / 'index.js')],
                           check=True, capture_output=True, timeout=30)
        return 0
    root = Path.home() / 'Library' / 'Application Support' / 'AutoStation' / name
    os.environ['AUTOMAGIX_HOME'] = str(root)
    if (root / 'wrapper-core/wrapper_core/__init__.py').is_file():
        sys.path.insert(0, str(root / 'wrapper-core'))
    os.environ['AUTOMAGIX_NODE'] = str(root / 'execution-framework/node/node')
    if sys.stdout is None or sys.stderr is None:
        root.mkdir(parents=True, exist_ok=True)
        root.chmod(0o700)
        log = root / 'installer.log'
        if log.exists() and log.stat().st_size > 2_000_000:
            log.replace(root / 'installer.previous.log')
        stream = log.open('a', encoding='utf-8', buffering=1)
        log.chmod(0o600)
        sys.stdout = sys.stdout or stream
        sys.stderr = sys.stderr or stream
    activate_pending(root, sys.argv)
    if len(sys.argv) > 2 and sys.argv[1] == '--module':
        module = sys.argv[2]
        if module not in {'wrapper_core', 'wrapper_core.macos'}:
            raise SystemExit('Unsupported runtime module')
        sys.argv = [module] + sys.argv[3:]
        runpy.run_module(module, run_name='__main__')
        return
    if len(sys.argv) > 2 and sys.argv[1] == '--payload':
        script = Path(sys.argv[2]).resolve()
        sys.argv = [str(script)] + sys.argv[3:]
        sys.path.insert(0, str(script.parent))
        runpy.run_path(str(script), run_name='__main__')
        return
    app = next((p for p in Path(sys.executable).resolve().parents if p.suffix == '.app'), None)
    if app is None:
        raise SystemExit('Run this installer from its macOS application bundle')
    destination = Path.home() / 'Applications' / 'AutoStation' / f'{name}.app'
    # Schedule targets must survive ejecting the downloaded disk image.
    if app != destination.resolve():
        destination.parent.mkdir(parents=True, exist_ok=True)
        staged = destination.with_name(name + '-' + uuid.uuid4().hex + '.app')
        subprocess.run(['/usr/bin/ditto', str(app), str(staged)], check=True, timeout=600)
        previous = destination.with_name(name + '.previous.app')
        if previous.exists():
            shutil.rmtree(previous)
        had_previous = destination.exists()
        try:
            if had_previous:
                destination.rename(previous)
            staged.rename(destination)
            binary = destination / 'Contents' / 'MacOS' / name
            arguments = ['--install-only'] if '--install-only' in sys.argv else ['--install']
            subprocess.Popen([str(binary)] + arguments, start_new_session=True)
        except BaseException:
            if destination.exists():
                shutil.rmtree(destination)
            if had_previous and previous.exists():
                previous.rename(destination)
            raise
        return
    from wrapper_core.paths import Paths
    from wrapper_core.selfheal import install_bundled, read_installed, write_installed
    from wrapper_core.util import write_json, read_json, sha256_file
    from wrapper_core.lifecycle import install_automation, uninstall_automation
    from wrapper_core.runner import run_automation
    # Separate native runtime homes prevent a Windows component artifact or another
    # app's uninstall from overwriting this automation's bundled executable/runtime.
    root = Path.home() / 'Library' / 'Application Support' / 'AutoStation' / name
    root.mkdir(parents=True, exist_ok=True)
    root.chmod(0o700)
    os.environ['AUTOMAGIX_HOME'] = str(root)
    paths = Paths().ensure()
    if '--uninstall' in sys.argv:
        result = uninstall_automation(name, paths)
        if result.get('error'):
            raise RuntimeError(result['error'])
        shutil.rmtree(destination)
        previous = destination.with_name(name + '.previous.app')
        if previous.exists():
            shutil.rmtree(previous)
        return 0
    payload = resources / 'payload.zip'
    if sha256_file(payload) != config['payload_sha256']:
        raise SystemExit('Bundled automation failed its checksum verification')
    bundled = root / 'bundled'
    bundled.mkdir(exist_ok=True)
    shutil.copy2(payload, bundled / f'{name}.zip')
    write_json(bundled / f'{name}.json', {'sha256': config['payload_sha256'], 'version': config['version']})
    install_bundled(paths, name)
    framework = resources / 'execution-framework'
    installed = read_installed(paths)
    if not (paths.wrapper_core / 'wrapper_core/__init__.py').is_file():
        shutil.copytree(resources / 'wrapper-core', paths.wrapper_core, dirs_exist_ok=True)
    if framework.is_dir() and (not installed['components'].get('execution-framework') or not (paths.framework / 'node/node').is_file()):
        shutil.copytree(framework, paths.framework, dirs_exist_ok=True)
        installed['components']['execution-framework'] = config['framework_version']
        write_json(paths.framework / 'platform.json', {'platform': 'macos-' + config['arch']})
    installed['components'].setdefault('wrapper-core', config['wrapper_version'])
    write_installed(paths, installed)
    existing = read_json(paths.platform_json, {}) or {}
    defaults = {'ring': config['ring'], 'registry_url': config['registry_url'],
        'registry_pubkeys': config.get('registry_pubkeys', []), 'log_transport': 'dir',
        'log_remote': str(root / 'local-logs')}
    for key, value in defaults.items():
        existing.setdefault(key, value)
    write_json(paths.platform_json, existing)
    result = install_automation(name, paths)
    if not result.get('ok'):
        raise SystemExit(result.get('error', 'Automation installation failed'))
    if '--install-only' in sys.argv:
        return 0
    outcome = run_automation(name, paths=paths)
    return outcome.exit_code


if __name__ == '__main__':
    raise SystemExit(main())
