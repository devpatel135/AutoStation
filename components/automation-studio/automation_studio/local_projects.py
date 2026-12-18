"""Bounded local source editing inside the existing Studio companion.

Imports never execute files or install dependencies. Only registered projects below
~/autostation-projects are exposed. The OS user remains the trust boundary.
"""
from __future__ import annotations
import base64
import binascii
import contextlib
import hashlib
import io
import json
import os
import re
import stat
import tempfile
import zipfile
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import Response
from wrapper_core import miniyaml
from . import source_assets

MAX_FILES, MAX_FILE, MAX_TOTAL, MAX_ZIP = 100, 250000, 750000, 700000
NAME = re.compile(r'automation-[a-z0-9]+(?:-[a-z0-9]+)*\Z')
MARKER = '.autostation-project.json'
EXTENSIONS = {'.py', '.js', '.mjs', '.cjs', '.json', '.yaml', '.yml', '.md', '.txt', '.toml', '.html', '.css', '.csv'}
FORBIDDEN = {'node_modules', '__pycache__', '.git', '.env', '.npmrc', '.pypirc', 'setup.py', 'setup.cfg',
             'pip.conf', 'pip.ini', 'makefile', 'dockerfile', 'id_rsa', 'id_ed25519', 'credentials', 'secrets'}
SECRET = re.compile(r'-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b')


def reject(condition, detail, code=422):
    if not condition:
        raise HTTPException(status_code=code, detail=detail)


def root_dir():
    home = Path.home().resolve()
    root = home / 'autostation-projects'
    reject(not root.is_symlink(), 'Managed project root cannot be a symlink', 400)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    reject(root.resolve().parent == home, 'Managed project root escapes home', 400)
    return root


@contextlib.contextmanager
def locked():
    root = root_dir()
    with open(root / '.authoring.lock', 'a+b') as lock:
        try:
            if os.name == 'nt':
                import msvcrt
                lock.seek(0)
                if not lock.read(1):
                    lock.write(b'0'); lock.flush()
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise HTTPException(status_code=409, detail='Another authoring operation is in progress; retry') from None
        try:
            yield root
        finally:
            if os.name == 'nt':
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def safe_name(name):
    reject(isinstance(name, str) and 1 <= len(name) <= 100 and NAME.fullmatch(name), 'Invalid automation project name', 400)
    return name


def safe_path(name):
    reject(isinstance(name, str) and 1 <= len(name) <= 240, 'Invalid source path', 400)
    reject(not name.startswith('/') and not any(ord(c) < 32 or c in '\\:<>"|?*' for c in name), 'Unsafe source path', 400)
    reject(name.isascii(), 'Source paths must use ASCII names for cross-platform consistency', 400)
    parts = name.split('/')
    reject(all(p and p not in {'.', '..'} and not p.endswith((' ', '.')) for p in parts), 'Unsafe source path', 400)
    for part in parts:
        lower = part.casefold()
        reject(lower not in FORBIDDEN and not lower.startswith('.env') and not
               re.fullmatch(r'(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?', lower), 'Secret, dependency or reserved path is not permitted', 400)
        reject(not part.startswith('.') or part in {'.github', '.gitlab-ci.yml', '.gitignore', '.gitattributes', '.editorconfig'}, 'Hidden source files are not supported', 400)
    reject((Path(parts[-1]).suffix.casefold() in EXTENSIONS or source_assets.binary_path(name)) or parts[-1] in {'LICENSE', '.gitignore', '.gitattributes', '.editorconfig'}, 'Only supported text source/assets may be imported or edited', 400)
    reject(not name.casefold().endswith(('.key', '.pem', '.pfx', '.p12', '.dpapi')), 'Secret files cannot be imported', 400)
    return name


def check_text(name, text):
    safe_path(name)
    reject(isinstance(text, str) and '\0' not in text and len(text.encode('utf-8')) <= MAX_FILE, 'Source file must be bounded UTF-8 text')
    reject(not SECRET.search(text), 'Private key or access-key material is not permitted')
    if name == 'autostation.settings.json':
        from .project_settings import validate_config
        try:
            validate_config(json.loads(text))
        except (ValueError, RecursionError):
            raise HTTPException(status_code=422, detail='Invalid project settings JSON') from None
    if name.casefold().endswith('package.json'):
        try:
            package = json.loads(text)
        except ValueError:
            raise HTTPException(status_code=422, detail='package.json must be valid JSON') from None
        reject(isinstance(package, dict) and not package.get('scripts'), 'Package lifecycle/dependency scripts are not imported')
    if name.casefold().endswith('pyproject.toml'):
        reject(not re.search(r'^\s*\[build-system\]', text, re.M), 'Python dependency build scripts are not imported')
    return text


def validate(files, expected=None):
    reject(isinstance(files, dict) and 1 <= len(files) <= MAX_FILES, 'Project must contain 1–100 text files')
    seen, total, prefixes = set(), 0, {}
    for name, text in files.items():
        if isinstance(text, bytes):
            safe_path(name)
            reject(source_assets.binary_path(name), 'Only supported binary data assets are permitted')
            source_assets.check_png(text)
        else:
            check_text(name, text)
        key = name.casefold()
        reject(key not in seen, 'Source paths collide on case-insensitive filesystems')
        seen.add(key)
        for i in range(1, len(name.split('/')) + 1):
            prefix = '/'.join(name.split('/')[:i])
            reject(prefix.casefold() not in prefixes or prefixes[prefix.casefold()] == prefix,
                   'Source directories collide on case-insensitive filesystems')
            prefixes[prefix.casefold()] = prefix
        total += len(text if isinstance(text, bytes) else text.encode('utf-8'))
    reject(total <= MAX_TOTAL, 'Project exceeds 750000 source bytes')
    reject(not any('/'.join(name.split('/')[:i]).casefold() in seen for name in files for i in range(1, len(name.split('/')))), 'A source path cannot be both a file and a directory')
    reject('automation.yaml' in files, 'Project needs automation.yaml')
    try:
        descriptor = miniyaml.loads(files['automation.yaml'])
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail='Invalid automation.yaml') from None
    reject(isinstance(descriptor, dict), 'automation.yaml must be an object')
    name = safe_name(descriptor.get('name'))
    reject(expected is None or name == expected, 'Project descriptor name cannot change')
    runtime, entry = descriptor.get('runtime', 'python'), descriptor.get('entrypoint')
    reject(isinstance(runtime, str) and runtime in {'python', 'node'}, 'Only Python and Node project sources are supported')
    safe_path(entry)
    reject(entry in files and entry.endswith('.py' if runtime == 'python' else ('.js', '.mjs', '.cjs')), 'Entrypoint is missing or incompatible')
    if 'autostation.settings.json' in files:
        from .project_settings import validate_config
        validate_config(json.loads(files['autostation.settings.json']), name)
    source_assets.validate(files)
    return descriptor


def project_dir(name):
    root = root_dir()
    directory = root / safe_name(name)
    reject(not directory.is_symlink() and directory.is_dir() and directory.resolve().parent == root.resolve(), 'Project not found', 404)
    marker = directory / MARKER
    reject(not marker.is_symlink() and marker.is_file() and marker.read_text(encoding='utf-8') == name, 'Project is not registered for local editing', 404)
    return directory


def read_files(directory):
    files, visited = {}, 0
    ignored = {'.git', '__pycache__', '.pytest_cache', 'node_modules', '.venv', 'venv'}
    for current, directories, names in os.walk(directory, followlinks=False):
        here = Path(current)
        kept = []
        for name in sorted(directories):
            if name in ignored:
                continue  # generated/dependency state is neither edited nor exported
            item = here / name
            reject(not item.is_symlink(), 'Project contains a symlink; editing/export is blocked', 400)
            safe_path(item.relative_to(directory).as_posix() + '/placeholder.txt')
            kept.append(name)
            visited += 1
            reject(visited <= MAX_FILES + 20, 'Project has too many source directories')
        directories[:] = kept
        for name in sorted(names):
            item = here / name
            relative = item.relative_to(directory).as_posix()
            if relative == MARKER:
                continue
            reject(not item.is_symlink(), 'Project contains a symlink; editing/export is blocked', 400)
            reject(item.is_file() and item.stat().st_size <= MAX_FILE, 'Project contains an unsupported/oversized file')
            try:
                with open(item, 'rb') as source:
                    raw = source.read(MAX_FILE + 1)
                reject(len(raw) <= MAX_FILE, 'Source file exceeds supported size')
                files[relative] = raw if source_assets.binary_path(relative) else raw.decode('utf-8')
            except UnicodeError:
                raise HTTPException(status_code=422, detail='Only UTF-8 text assets are supported') from None
            reject(len(files) <= MAX_FILES, 'Project contains too many files')
    validate(files, directory.name)
    return files


def digest(files):
    canonical = {path: ({'binary_sha256': hashlib.sha256(value).hexdigest(), 'size': len(value)} if isinstance(value, bytes) else value) for path, value in files.items()}
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


def summary(directory, contents=False):
    files = read_files(directory)
    return {'name': directory.name, 'digest': digest(files), 'files': {k: v for k, v in files.items() if isinstance(v, str)} if contents else sorted(files),
            'assets': source_assets.asset_manifest(files)['assets'],
            'runtime': miniyaml.loads(files['automation.yaml']).get('runtime', 'python')}


def register(directory):
    """Unsupported generated projects remain successful source drafts outside the editor."""
    try:
        directory = Path(directory)
        if directory.parent.resolve() != root_dir().resolve() or directory.is_symlink():
            return False
        safe_name(directory.name)
        read_files(directory)
        marker = directory / MARKER
        reject(not marker.is_symlink(), 'Invalid local project registration', 400)
        marker.write_text(directory.name, encoding='utf-8')
        return True
    except (HTTPException, OSError, UnicodeError):
        return False


def import_zip(encoded, expected_sha256=None):
    reject(isinstance(encoded, str) and len(encoded) <= MAX_ZIP * 4 // 3 + 4, 'ZIP import exceeds supported size')
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(status_code=422, detail='Import must be a base64 ZIP') from None
    reject(len(raw) <= MAX_ZIP, 'ZIP import exceeds supported size')
    if expected_sha256 is not None:
        reject(isinstance(expected_sha256, str) and re.fullmatch(r'[0-9a-f]{64}', expected_sha256), 'Expected archive SHA-256 must be 64 lowercase hexadecimal characters')
        reject(hashlib.sha256(raw).hexdigest() == expected_sha256, 'Draft ZIP digest does not match the reviewed handoff', 409)
    files, folded, total = {}, set(), 0
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            reject(len(archive.infolist()) <= MAX_FILES + 20, 'ZIP contains too many entries')
            for member in archive.infolist():
                reject(not member.flag_bits & 1, 'Encrypted ZIP files are not imported')
                mode = member.external_attr >> 16
                reject(not stat.S_ISLNK(mode), 'ZIP symlinks are forbidden', 400)
                reject(not mode or stat.S_IFMT(mode) in (0, stat.S_IFREG, stat.S_IFDIR), 'ZIP special files are forbidden', 400)
                if member.is_dir():
                    safe_path(member.filename.rstrip('/') + '/placeholder.txt')
                    continue
                name = safe_path(member.filename)
                reject(name.casefold() not in folded, 'Duplicate or case-colliding ZIP paths')
                folded.add(name.casefold())
                reject(member.file_size <= MAX_FILE, 'ZIP file exceeds the source-file limit')
                total += member.file_size
                reject(total <= MAX_TOTAL, 'ZIP expanded size exceeds source limit')
                data = archive.read(member)
                reject(len(data) == member.file_size, 'ZIP size mismatch')
                files[name] = data if source_assets.binary_path(name) else data.decode('utf-8')
    except (zipfile.BadZipFile, UnicodeError, RuntimeError, NotImplementedError):
        raise HTTPException(status_code=422, detail='Import must be an unencrypted UTF-8 source ZIP') from None
    source_assets.add_manifest(files)
    descriptor = validate(files)
    name = descriptor['name']
    with locked() as root:
        target = root / name
        reject(not target.exists() and not target.is_symlink(), 'Project already exists; import cannot overwrite it', 409)
        with tempfile.TemporaryDirectory(prefix='.import-', dir=root) as stage:
            stage = Path(stage)
            for path, text in files.items():
                destination = stage / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(text if isinstance(text, bytes) else text.encode('utf-8'))
            (stage / MARKER).write_text(name, encoding='utf-8')
            os.replace(stage, target)
        return summary(target, True)


def edit(name, path, text, expected):
    with locked():
        directory = project_dir(name)
        files = read_files(directory)
        reject(isinstance(expected, str) and digest(files) == expected, 'Project changed; reload before saving', 409)
        path = safe_path(path)
        reject(path in files, 'Editor updates existing project files only', 404)
        reject(isinstance(files[path], str), 'Binary data assets are read-only in the text editor')
        check_text(path, text)
        files[path] = text
        validate(files, name)
        destination = directory / path
        with tempfile.NamedTemporaryFile(mode='wb', dir=destination.parent, prefix='.edit-', delete=False) as handle:
            staging = Path(handle.name)
            try:
                handle.write(text.encode('utf-8'))
                handle.flush()
                os.fsync(handle.fileno())
            except BaseException:
                staging.unlink(missing_ok=True)
                raise
        try:
            os.replace(staging, destination)
        finally:
            staging.unlink(missing_ok=True)
        return summary(directory, True)


def declare_dependencies(name, expected, config):
    with locked():
        directory = project_dir(name)
        files = read_files(directory)
        reject(isinstance(expected, str) and digest(files) == expected, 'Project changed; reload before saving', 409)
        try:
            text = json.dumps(config, sort_keys=True, indent=2, allow_nan=False) + '\n'
        except (ValueError, TypeError):
            raise HTTPException(422, 'Invalid dependency declaration') from None
        files[source_assets.DEPENDENCIES] = text
        validate(files, name)
        with tempfile.NamedTemporaryFile(mode='wb', dir=directory, prefix='.edit-', delete=False) as handle:
            staging = Path(handle.name)
            try:
                handle.write(text.encode('utf-8')); handle.flush(); os.fsync(handle.fileno())
            except BaseException:
                staging.unlink(missing_ok=True)
                raise
        try:
            os.replace(staging, directory/source_assets.DEPENDENCIES)
        finally:
            staging.unlink(missing_ok=True)
        return summary(directory, True)


def export(name):
    with locked():
        files = read_files(project_dir(name))
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for path, text in sorted(files.items()):
                item = zipfile.ZipInfo(path, (2020, 1, 1, 0, 0, 0))
                item.compress_type = zipfile.ZIP_DEFLATED
                item.create_system = 3
                item.external_attr = 0o100644 << 16
                archive.writestr(item, text if isinstance(text, bytes) else text.encode('utf-8'))
        return output.getvalue()


def routes(app):
    @app.get('/api/local-projects')
    def projects():
        result = []
        with locked() as root:
            for directory in sorted(root.iterdir()):
                if directory.is_dir() and not directory.is_symlink() and NAME.fullmatch(directory.name):
                    marker = directory / MARKER
                    if marker.is_file() and not marker.is_symlink():
                        try:
                            result.append(summary(project_dir(directory.name)))
                        except (HTTPException, OSError, UnicodeError) as exc:
                            result.append({'name': directory.name, 'files': [], 'runtime': 'unavailable',
                                           'error': exc.detail if isinstance(exc, HTTPException) else 'Project cannot be read safely'})
        return result

    @app.post('/api/local-projects/import')
    def import_project(body: dict):
        reject(set(body) in ({'archive_base64'}, {'archive_base64','expected_sha256'}), 'Import requires archive_base64 and optional expected_sha256')
        return import_zip(body['archive_base64'], body.get('expected_sha256'))

    @app.get('/api/local-projects/{name}')
    def read_project(name: str):
        with locked():
            return summary(project_dir(name), True)

    @app.put('/api/local-projects/{name}/file')
    def write_project(name: str, body: dict):
        reject(set(body) == {'path', 'content', 'digest'}, 'Save requires path, content and digest')
        return edit(name, body['path'], body['content'], body['digest'])

    @app.put('/api/local-projects/{name}/dependencies')
    def dependencies(name: str, body: dict):
        reject(set(body) == {'digest','declaration'}, 'Provide digest and dependency declaration')
        return declare_dependencies(name, body['digest'], body['declaration'])

    @app.post('/api/local-projects/{name}/export')
    def export_project(name: str):
        data = export(safe_name(name))
        return Response(data, media_type='application/zip', headers={
            'Content-Disposition': f'attachment; filename="{name}.zip"', 'X-Content-SHA256': hashlib.sha256(data).hexdigest()})
