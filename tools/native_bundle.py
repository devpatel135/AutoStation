#!/usr/bin/env python3
"""Shared native framework input verification for per-automation installers.

This module does not build a separate desktop installer. The existing macOS
per-automation builder reuses its target checks and trusted framework staging.
The CLI only calculates the deterministic digest during trusted build preparation.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import platform
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def target(system=None, machine=None):
    system, machine = system or platform.system(), (machine or platform.machine()).lower()
    os_name = {'Darwin': 'macos', 'Windows': 'windows'}.get(system)
    arch = {'arm64': 'arm64', 'aarch64': 'arm64', 'amd64': 'x64', 'x86_64': 'x64'}.get(machine)
    if not os_name or not arch or (os_name == 'windows' and arch != 'x64'):
        raise ValueError(f'Unsupported native build target: {system}/{machine}')
    return os_name, arch

def framework_tree_digest(directory):
    """Stable SHA256 over file paths, executable bits and bytes; no symlinks/dev files.

    Obtain the expected digest from a trusted build/mirror. Calculating a digest
    from an untrusted tree does not establish provenance.
    """
    import stat
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Framework must be a regular directory')
    digest, total, count = hashlib.sha256(), 0, 0
    for path in sorted(root.rglob('*')):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise ValueError('Framework cannot contain symlinks or special files')
        if path.is_dir():
            continue
        if path.name in {'.env', '.npmrc', 'id_rsa', 'id_ed25519'} or path.suffix in {'.pem', '.key'}:
            raise ValueError('Framework contains a secret-looking file')
        total += info.st_size
        count += 1
        if total > 1_000_000_000 or count > 50000:
            raise ValueError('Framework exceeds 1 GB or 50000 files')
        relative = path.relative_to(root).as_posix().encode('utf-8')
        digest.update(len(relative).to_bytes(4, 'big') + relative)
        digest.update(bytes([bool(info.st_mode & 0o111)]))
        digest.update(info.st_size.to_bytes(8, 'big'))
        with path.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(chunk)
    return digest.hexdigest()

def stage_framework(directory, expected, destination, os_name, arch, runner=None):
    if not re.fullmatch(r'[0-9a-f]{64}', expected or ''):
        raise ValueError('Framework requires a trusted 64-hex SHA256 tree digest')
    if Path(directory).is_symlink():
        raise ValueError('Framework root cannot be a symlink')
    source = Path(directory).resolve()
    if framework_tree_digest(source) != expected:
        raise ValueError('Framework SHA256 mismatch')
    destination = Path(destination).resolve()
    if source == destination or destination in source.parents:
        raise ValueError('Framework source must be separate from staging destination')
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination, copy_function=shutil.copy2)
    if framework_tree_digest(destination) != expected:
        raise ValueError('Framework changed while staging')
    framework = json.loads((destination / 'package.json').read_text())
    expected_framework = json.loads((ROOT / 'components/execution-framework/package.json').read_text())
    if framework.get('name') != 'execution-framework' or framework.get('version') != expected_framework['version']:
        raise ValueError('Framework package identity/version differs from this source release')
    playwright = json.loads((destination / 'node_modules/playwright-core/package.json').read_text())
    pinned = expected_framework['dependencies']['playwright-core']
    if framework.get('dependencies', {}).get('playwright-core') != pinned or playwright.get('version') != pinned:
        raise ValueError('playwright-core does not match the exact pinned version')
    for needed in ('index.js', 'lib/wrapper.js', 'node_modules/playwright-core/index.js'):
        if not (destination / needed).is_file():
            raise ValueError('Framework is incomplete: ' + needed)
    node = destination / 'node' / ('node.exe' if os_name == 'windows' else 'node')
    if not node.is_file():
        raise ValueError('Native Node executable missing')
    execute = runner or subprocess.run
    check = execute([str(node), '-p', 'JSON.stringify({platform:process.platform,arch:process.arch,version:process.version})'],
                    capture_output=True, text=True, check=True, timeout=20)
    native = json.loads(check.stdout)
    if native.get('platform') != {'macos': 'darwin', 'windows': 'win32'}[os_name] or native.get('arch') != {'arm64': 'arm64', 'x64': 'x64'}[arch]:
        raise ValueError('Node operating system or architecture mismatch')
    if not re.fullmatch(r'v\d+\.\d+\.\d+', native.get('version', '')) or int(native['version'][1:].split('.')[0]) < 18:
        raise ValueError('Node 18 or later is required')
    return {'sha256': expected, 'node_version': native['version'], 'playwright_version': pinned}

def run(cmd):
    subprocess.run(list(map(str, cmd)), check=True, timeout=1800)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--framework-digest-dir', type=Path, required=True)
    args = parser.parse_args()
    print(framework_tree_digest(args.framework_digest_dir))


if __name__ == '__main__':
    main()
