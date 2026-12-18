"""Prepare manual GitHub handoff commands; never execute git, push or send credentials."""
from __future__ import annotations
import re
import shlex
from pathlib import Path
from . import local_projects as p


def ps(value):
    return "'" + re.sub("['\u2018-\u201b]", lambda m: m[0] * 2, str(value)) + "'"


def prepare(name, body):
    p.reject(isinstance(body, dict) and set(body) == {'repository', 'checkout', 'branch', 'digest'}, 'Provide repository, checkout, branch and digest')
    repository, checkout, branch = body['repository'], body['checkout'], body['branch']
    p.reject(isinstance(repository, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', repository), 'Use a GitHub owner/repository name')
    p.reject(isinstance(branch, str) and re.fullmatch(r'codex/[a-z0-9][a-z0-9-]{1,80}', branch), 'Use codex/lowercase-branch-name')
    p.reject(isinstance(checkout, str) and 1 <= len(checkout) <= 500 and not any(ord(c) < 32 for c in checkout), 'Invalid local checkout path')
    home, repo = Path.home().resolve(), Path(checkout).expanduser().resolve()
    p.reject(repo.is_dir() and (repo / '.git').exists() and (repo == home or home in repo.parents), 'Choose an existing local Git checkout beneath your home directory')
    with p.locked():
        source = p.project_dir(name); files = p.read_files(source)
        p.reject(body['digest'] == p.digest(files), 'Project changed; reload before preparing handoff', 409)
        relative = 'components/automations/' + name
        target = repo / relative
        for filename in files:
            path = target / filename
            p.reject(repo in path.resolve().parents and not path.is_symlink(), 'Checkout target contains unsafe symlink paths', 400)
            p.reject(not any(parent.is_symlink() for parent in path.parents if parent != repo and repo in parent.parents), 'Checkout ancestors contain symlinks', 400)
        q = shlex.quote
        bash = ['set -eu', 'git -C ' + q(str(repo)) + ' status --short',
                '[ -z "$(git -C ' + q(str(repo)) + ' status --porcelain)" ] || { echo "Checkout has local changes; stop and review them"; exit 1; }',
                'git -C ' + q(str(repo)) + ' switch -c ' + q(branch)]
        powershell = ["$ErrorActionPreference = 'Stop'", 'git -C ' + ps(repo) + ' status --short',
            'if ($LASTEXITCODE -ne 0) { throw "Git status failed" }',
            '$changes = git -C ' + ps(repo) + ' status --porcelain',
            'if ($LASTEXITCODE -ne 0 -or $changes) { throw "Checkout has local changes or status failed; stop and review" }',
            'git -C ' + ps(repo) + ' switch -c ' + ps(branch), 'if ($LASTEXITCODE -ne 0) { throw "Branch creation failed" }']
        for directory in sorted({str((target / filename).parent) for filename in files}):
            bash.append('mkdir -p ' + q(directory))
            powershell.append('New-Item -ItemType Directory -Force -Path ' + ps(directory) + ' | Out-Null')
        for filename in sorted(files):
            bash.append('cp ' + q(str(source / filename)) + ' ' + q(str(target / filename)))
            powershell.append('Copy-Item -LiteralPath ' + ps(source / filename) + ' -Destination ' + ps(target / filename))
        title = 'automation: update ' + name
        description = 'Reviewed local source handoff. Source digest: ' + p.digest(files) + '. Runtime tests and release approval remain required.'
        for command in ('add -- ' + q(relative), 'diff --cached --stat', 'diff --cached', 'commit -m ' + q(title) + ' -m ' + q(description), 'push -u origin ' + q(branch)):
            bash.append('git -C ' + q(str(repo)) + ' ' + command)
        for command in ('add -- ' + ps(relative), 'diff --cached --stat', 'diff --cached', 'commit -m ' + ps(title) + ' -m ' + ps(description), 'push -u origin ' + ps(branch)):
            powershell.extend(['git -C ' + ps(repo) + ' ' + command, 'if ($LASTEXITCODE -ne 0) { throw "Git operation failed" }'])
        bash.append('gh pr create --draft --repo ' + q(repository) + ' --base main --head ' + q(branch) + ' --title ' + q(title) + ' --body ' + q(description))
        powershell.append('gh pr create --draft --repo ' + ps(repository) + ' --base main --head ' + ps(branch) + ' --title ' + ps(title) + ' --body ' + ps(description))
        return {'project': name, 'digest': p.digest(files), 'files': sorted(files),
                'bash': '\n'.join(bash), 'powershell': '\n'.join(powershell),
                'notice': 'Commands only: nothing copied, committed, pushed or sent. Review files, test the target system, then run desired commands yourself. Existing files are updated; obsolete tracked files are not removed automatically.'}


def routes(app):
    @app.post('/api/local-projects/{name}/handoff')
    def handoff(name: str, body: dict):
        return prepare(name, body)
