#!/usr/bin/env python3
"""Project existing named-chain state and checkpoint before publishing the registry.

Without --publish this performs local computation only. Production GitHub Pages
passes its protected triggers checkout SHA. A missing/stale branch fails closed.
"""
from __future__ import annotations
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'components'/name) for name in ('wrapper-core','automation-registry','automation-logging')]
from registry.cli import main as registry_main


def main(argv=None):
    values=list(sys.argv[1:] if argv is None else argv)
    values=['--git' if item=='--publish' else item for item in values]
    return registry_main(['pipeline-checkpoint',*values])


if __name__=='__main__':
    raise SystemExit(main())
