"""Explicit OS credential backends; never auto-select a plaintext keyring backend."""
from __future__ import annotations
import sys


def backend(platform=None):
    platform = platform or sys.platform
    try:
        if platform == 'darwin':
            from keyring.backends.macOS import Keyring
        elif platform == 'win32':
            from keyring.backends.Windows import WinVaultKeyring as Keyring
        else:
            raise RuntimeError('Native credential storage supports macOS and Windows only')
    except ImportError as exc:
        raise RuntimeError('Native credential dependency missing; install wrapper-core[native] or repair AutoStation') from exc
    return Keyring()


def read(target):
    return backend().get_password('AutoStation', target)


def write(target, value):
    backend().set_password('AutoStation', target, value)


def delete(target):
    vault = backend()
    if vault.get_password('AutoStation', target) is None:
        return False
    vault.delete_password('AutoStation', target)
    return True
