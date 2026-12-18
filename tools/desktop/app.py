"""Local companion for the existing Pages application and Studio authoring APIs.

No new accounts, workspace database or release system: source/permissions and
changes continue through the existing GitHub/GitLab registry pipelines.
"""
from __future__ import annotations
import argparse
import os
import sys
import threading
import webbrowser
from pathlib import Path


def main(argv=None):
    p = argparse.ArgumentParser(description='AutoStation desktop companion')
    p.add_argument('--port', type=int, default=8765)
    p.add_argument('--home', type=Path, default=Path.home() / '.autostation-desktop')
    p.add_argument('--registry', type=Path, help='Existing registry build directory; defaults to bundled real manifest')
    p.add_argument('--no-browser', action='store_true')
    args = p.parse_args(argv)
    if not 1 <= args.port <= 65535:
        p.error('Port must be 1–65535')
    resources = Path(os.environ.get('AUTOSTATION_RESOURCE_ROOT', Path(__file__).resolve().parents[2]))
    for path in (resources / 'tools', resources / 'tools/site'):
        sys.path.insert(0, str(path))
    home = args.home.expanduser().resolve()
    home.mkdir(parents=True, exist_ok=True)
    if os.name != 'nt':
        home.chmod(0o700)
    site = resources / 'site'
    if args.registry or not (site / 'index.html').is_file():
        site = home / 'site'
        import build_site
        build_site.build(site, repo=resources, registry=args.registry)
    os.environ['AUTOSTATION_SITE_DIR'] = str(site)
    from automation_studio.server import app
    import uvicorn
    url = f'http://127.0.0.1:{args.port}/'
    print(f'AutoStation: {url}', flush=True)
    if not args.no_browser:
        timer = threading.Timer(1.5, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()
    uvicorn.run(app, host='127.0.0.1', port=args.port, proxy_headers=False, access_log=False)


if __name__ == '__main__':
    main()
