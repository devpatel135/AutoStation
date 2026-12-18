"""Mac application-entry-only native TLS and staged-wrapper activation."""
from __future__ import annotations
import os
from pathlib import Path
import ssl
import subprocess
import sys


def configure_tls():
    if sys.platform != 'darwin':
        return False
    configured = os.environ.get('AUTOSTATION_CA_BUNDLE') or os.environ.get('SSL_CERT_FILE')
    extra_ca = Path(configured).expanduser().resolve() if configured else None
    if extra_ca is not None and not extra_ca.is_file():
        raise RuntimeError('Configured enterprise CA bundle is missing; repair the CA path before starting AutoStation')
    try:
        import truststore
    except ImportError as exc:
        raise RuntimeError('Native TLS dependency missing; repair AutoStation or install wrapper-core[native]') from exc
    # OS certificate trust; verification and hostname checks remain enabled.
    truststore.inject_into_ssl()
    if extra_ca is not None:
        original = ssl.create_default_context
        def with_enterprise_ca(*args, **kwargs):
            context = original(*args, **kwargs)
            context.load_verify_locations(cafile=str(extra_ca))
            return context
        ssl.create_default_context = with_enterprise_ca
    return True


def activate_pending(root, argv):
    pending = Path(root) / 'wrapper-core.pending'
    if not pending.exists() or list(argv[1:4]) == ['--module', 'wrapper_core', 'apply-pending']:
        return False
    from .selfheal import require_native_wrapper
    marker = pending / 'VERSION'
    require_native_wrapper(marker.read_text(encoding='utf-8').strip() if marker.exists() else 'unknown',
                           platform_key='macos-bootstrap')
    # Helper swaps sources and exits; exec imports the new code in a fresh process.
    subprocess.run([sys.executable, '--module', 'wrapper_core', 'apply-pending'],
                   check=True, timeout=120, stdin=subprocess.DEVNULL)
    if pending.exists():
        raise RuntimeError('Wrapper activation did not complete; retain the existing runtime for diagnosis')
    os.execv(sys.executable, [sys.executable] + list(argv[1:]))
    raise RuntimeError('Application restart unexpectedly returned')
