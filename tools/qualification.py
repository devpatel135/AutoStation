#!/usr/bin/env python3
"""Fail-closed qualification evidence for existing per-automation release artifacts.

Local hash chains detect editing but are not trusted attestations: an independent
release reviewer must inspect genuine native-machine evidence before promotion.
No signing keys or credentials are queried, and no installer payload or schedule is
executed. Production checks invoke read-only native signature-verification tools.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

CHECKS = {
    'acceptance01': 'Downloaded clean install on the advertised OS/architecture',
    'acceptance02': 'Provider permissions and denied/revoked operation checks',
    'acceptance03': 'Create/import and execute real supported automation paths',
    'acceptance04': 'Restart persistence and native credential confidentiality',
    'acceptance05': 'Dev/pilot/broad approval and rollback enforcement',
    'acceptance06': 'Supported pipeline dependency/failure/approval behavior',
    'acceptance07': 'Crash/disconnection and uncertain external-effect recovery',
    'acceptance08': 'Pause/cancel limitations, rollback and identity revocation',
    'acceptance09': 'Native credential and registry signing-key rotation',
    'acceptance10': 'Populated upgrade and backup/restore recovery',
    'acceptance11': 'Uninstall without harming another automation',
    'acceptance12': 'Independent-team onboarding and incident diagnosis',
}
MAX_FILE = 2_000_000_000


class QualificationError(ValueError):
    pass


def require(condition, detail):
    if not condition:
        raise QualificationError(detail)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def checksum(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def regular(path, root=None):
    path = Path(path)
    require(not path.is_symlink() and path.is_file(), 'Expected a regular file, not a symlink: ' + str(path))
    if root is not None:
        root = Path(root)
        require(not root.is_symlink(), 'Evidence root cannot be a symlink')
        root = root.resolve()
        # Reject links in every submitted relative path component, not just the leaf.
        absolute = Path(os.path.abspath(path))
        try:
            relative = absolute.relative_to(root)
        except ValueError:
            raise QualificationError('Evidence path is outside the evidence directory') from None
        cursor = root
        for part in relative.parts:
            cursor = cursor / part
            require(not cursor.is_symlink(), 'Symlinks are not accepted in evidence paths')
    require(stat.S_ISREG(path.stat().st_mode) and path.stat().st_size <= MAX_FILE, 'File is not regular or exceeds 2 GB')
    return path


def file_digest(path, root=None):
    path = regular(path, root)
    result = hashlib.sha256()
    size = 0
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            size += len(block)
            require(size <= MAX_FILE, 'File exceeds 2 GB')
            result.update(block)
    return result.hexdigest(), size


def exclusive(path, value):
    path = Path(path)
    encoded = canonical(value) + b'\n'
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    path.chmod(0o444)


def init(root, artifact, automation, version, os_name, architecture, expected_signer='', channel='internal'):
    root, artifact = Path(root), regular(artifact)
    require(re.fullmatch(r'automation-[a-z0-9]+(?:-[a-z0-9]+)*', automation), 'Invalid automation name')
    require(re.fullmatch(r'\d+\.\d+\.\d+', version), 'Invalid release version')
    require((os_name, architecture) in {('windows', 'x64'), ('macos', 'x64'), ('macos', 'arm64')}, 'Unsupported OS/architecture')
    require(artifact.suffix.lower() == ('.exe' if os_name == 'windows' else '.dmg'), 'Artifact extension differs from target OS')
    pattern = r'[A-Z0-9]{10}' if os_name == 'macos' else r'[A-Fa-f0-9]{40}(?:[A-Fa-f0-9]{24})?'
    require(channel in {'internal', 'production'}, 'Unknown qualification channel')
    require((not expected_signer and channel == 'internal') or re.fullmatch(pattern, expected_signer), 'Production qualification needs a trusted Apple Team ID or Windows certificate thumbprint')
    require(not root.exists(), 'Qualification directory already exists; never reset existing evidence')
    digest, size = file_digest(artifact)
    require(size > 0, 'Artifact is empty')
    identity = {'automation': automation, 'version': version, 'os': os_name, 'architecture': architecture,
                'artifact': {'filename': artifact.name, 'sha256': digest, 'size': size},
                'expected_signer': expected_signer.upper(), 'channel': channel}
    candidate = {'schema_version': 1, 'candidate_id': checksum(identity), 'identity': identity, 'created_at': now()}
    root.mkdir(parents=True, mode=0o700)
    (root / 'events').mkdir(mode=0o700)
    (root / 'evidence').mkdir(mode=0o700)
    exclusive(root / 'candidate.json', candidate)
    return candidate


def load(root):
    root = Path(root)
    require(not root.is_symlink(), 'Qualification root cannot be a symlink')
    candidate_path = regular(root / 'candidate.json', root)
    require(candidate_path.stat().st_size <= 16000, 'Candidate record is oversized')
    candidate = json.loads(candidate_path.read_text())
    require(isinstance(candidate, dict) and isinstance(candidate.get('identity'), dict), 'Malformed candidate schema')
    identity = candidate['identity']
    require(isinstance(identity.get('channel'), str) and identity['channel'] in {'internal', 'production'} and isinstance(identity.get('artifact'), dict), 'Malformed candidate identity')
    artifact = identity['artifact']
    require(isinstance(artifact.get('filename'), str) and artifact['filename'] == Path(artifact['filename']).name and
            re.fullmatch(r'[a-f0-9]{64}', str(artifact.get('sha256', ''))) and type(artifact.get('size')) is int and
            0 < artifact['size'] <= MAX_FILE, 'Malformed artifact identity')
    require(candidate.get('schema_version') == 1 and candidate.get('candidate_id') == checksum(candidate.get('identity')),
            'Candidate identity is corrupt')
    return candidate


def ledger(root):
    root = Path(root)
    candidate = load(root)
    events_dir = root / 'events'
    require(not events_dir.is_symlink() and events_dir.is_dir(), 'Invalid event directory')
    events, previous = [], candidate['candidate_id']
    for sequence, path in enumerate(sorted(events_dir.iterdir()), 1):
        require(path.name == f'{sequence:06d}.json', 'Event sequence has gaps or unexpected files')
        regular(path, root)
        require(path.stat().st_size <= 200000, 'Evidence event exceeds size limit')
        event = json.loads(path.read_text())
        require(isinstance(event, dict), 'Malformed evidence event schema')
        claimed = event.pop('event_sha256', None)
        require(event.get('sequence') == sequence and event.get('previous') == previous and
                event.get('candidate_id') == candidate['candidate_id'] and claimed == checksum(event), 'Evidence log hash chain is corrupt')
        require(isinstance(event.get('check'), str) and event['check'] in set(CHECKS) | {'native-signature'}, 'Unknown check in evidence log')
        require(isinstance(event.get('status'), str) and event['status'] in {'pass', 'fail', 'blocked'}, 'Unknown evidence outcome')
        require(isinstance(event.get('evidence'), list) and 1 <= len(event['evidence']) <= 30, 'Malformed evidence file list')
        require(isinstance(event.get('observed_outcome'), str) and 20 <= len(event['observed_outcome']) <= 12000, 'Malformed observed outcome')
        for item in event['evidence']:
            require(isinstance(item, dict) and set(item) == {'path', 'sha256', 'size'}, 'Malformed evidence file schema')
            relative = safe_relative(item['path'])
            digest, size = file_digest(root / 'evidence' / relative, root / 'evidence')
            require(digest == item['sha256'] and size == item['size'], 'Evidence bytes changed: ' + str(relative))
        event['event_sha256'] = claimed
        events.append(event)
        previous = claimed
    return candidate, events


def safe_relative(value):
    require(isinstance(value, str) and 0 < len(value) <= 240 and '\\' not in value and ':' not in value,
            'Evidence file must be a bounded relative path')
    parts = value.split('/')
    require(all(p not in {'', '.', '..'} for p in parts) and not any(ord(c) < 32 for c in value), 'Unsafe evidence path')
    return Path(*parts)


def append(root, check, status, observer, outcome, evidence, *, native=False):
    require(check in CHECKS or (native and check == 'native-signature'), 'Signature results cannot be manually attested')
    require(status in {'pass', 'fail', 'blocked'}, 'Status must be pass, fail or blocked')
    require(isinstance(observer, str) and 2 <= len(observer.strip()) <= 120, 'Record the actual observer identity')
    require(isinstance(outcome, str) and 20 <= len(outcome.strip()) <= 12000, 'Describe a concrete observed outcome (20–12000 characters)')
    require(isinstance(evidence, list) and 1 <= len(evidence) <= 30, 'Attach 1–30 actual evidence files')
    root = Path(root)
    candidate, events = ledger(root)
    files = []
    for filename in evidence:
        relative = safe_relative(filename)
        digest, size = file_digest(root / 'evidence' / relative, root / 'evidence')
        require(size >= 16, 'Evidence file is empty or too short to support an observed result')
        files.append({'path': relative.as_posix(), 'sha256': digest, 'size': size})
    sequence = len(events) + 1
    event = {'sequence': sequence, 'candidate_id': candidate['candidate_id'],
        'previous': events[-1]['event_sha256'] if events else candidate['candidate_id'],
        'check': check, 'status': status, 'observer': observer.strip(), 'observed_outcome': outcome.strip(),
        'evidence': files, 'recorded_at': now()}
    event['event_sha256'] = checksum(event)
    try:
        exclusive(root / 'events' / f'{sequence:06d}.json', event)
    except FileExistsError:
        raise QualificationError('Evidence was recorded concurrently; retry without overwriting any event') from None
    return event


def verify_signature(root, artifact, runner=None, system=None, machine=None):
    root, artifact = Path(root), regular(artifact)
    candidate = load(root)
    identity = candidate['identity']
    require(identity.get('expected_signer'), 'Native publisher verification is blocked: no expected publisher identity configured')
    digest, size = file_digest(artifact)
    require((digest, size, artifact.name) == (identity['artifact']['sha256'], identity['artifact']['size'], identity['artifact']['filename']),
            'Artifact differs from candidate identity')
    system = system or platform.system()
    architecture = {'amd64': 'x64', 'x86_64': 'x64', 'arm64': 'arm64', 'aarch64': 'arm64'}.get((machine or platform.machine()).lower())
    target = {'Darwin': 'macos', 'Windows': 'windows'}.get(system)
    require(target == identity['os'] and architecture == identity['architecture'], 'Native signature checks require the exact advertised OS/architecture')
    runner = runner or subprocess.run
    if target == 'macos':
        team = identity['expected_signer']
        commands = [
            ['/usr/bin/codesign', '--verify', '--deep', '--strict', '--verbose=2', '-R',
             'anchor apple generic and certificate leaf[subject.OU] = "' + team + '"', str(artifact.resolve())],
            ['/usr/sbin/spctl', '--assess', '--type', 'open', '--context', 'context:primary-signature', '--verbose=4', str(artifact.resolve())],
        ]
    else:
        script = "$s=Get-AuthenticodeSignature -LiteralPath $env:AUTOSTATION_QUAL_ARTIFACT; $s | Select-Object Status,StatusMessage,@{n='Thumbprint';e={$_.SignerCertificate.Thumbprint}} | ConvertTo-Json -Compress; if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Thumbprint -ne $env:AUTOSTATION_QUAL_SIGNER) {exit 1}"
        commands = [['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script]]
    captured, success = [], True
    env = dict(os.environ, AUTOSTATION_QUAL_ARTIFACT=str(artifact.resolve()), AUTOSTATION_QUAL_SIGNER=identity['expected_signer'])
    for command in commands:
        try:
            result = runner(command, capture_output=True, text=True, timeout=120, check=False, env=env)
            captured.append({'command': command, 'returncode': result.returncode,
                             'stdout': result.stdout[-32000:], 'stderr': result.stderr[-32000:]})
            if result.returncode != 0:
                success = False
        except (OSError, subprocess.SubprocessError) as exc:
            captured.append({'command': command, 'error': str(exc)[:2000]})
            success = False
    require(file_digest(artifact) == (digest, size), 'Artifact changed during signature verification')
    filename = 'signature-' + os.urandom(12).hex() + '.json'
    exclusive(root / 'evidence' / filename, {'schema_version': 1, 'candidate_id': candidate['candidate_id'],
              'host': {'os': target, 'architecture': architecture}, 'checks': captured, 'observed_at': now()})
    append(root, 'native-signature', 'pass' if success else 'fail', 'native-signature-verifier',
           'Native signature and platform policy verification commands completed; inspect the attached actual outputs.', [filename], native=True)
    return success


def check(root, artifact, runner=None, system=None, machine=None, verify_native=None):
    candidate = load(root)
    production = candidate['identity']['channel'] == 'production'
    # Unsigned internal candidates do not require publisher credentials or trigger
    # native verification by default. Production checks always verify actual bytes.
    if production or verify_native:
        verify_signature(root, artifact, runner, system, machine)
    identity = candidate['identity']
    digest, size = file_digest(artifact)
    require((digest, size, Path(artifact).name) == (identity['artifact']['sha256'], identity['artifact']['size'], identity['artifact']['filename']),
            'Artifact differs from candidate identity')
    candidate, events = ledger(root)
    latest = {event['check']: event for event in events}
    states = {name: latest.get(name, {}).get('status', 'unperformed') for name in [*CHECKS, 'native-signature']}
    missing = [name for name, status in states.items() if status != 'pass']
    complete = all(states[name] == 'pass' for name in CHECKS)
    qualified = production and not missing
    return {'candidate_id': candidate['candidate_id'], 'channel': identity['channel'],
            'candidate_status': 'production-qualified-pending-review' if qualified else 'production-blocked' if production else 'internal-candidate',
            'qualified': qualified, 'production_qualified': qualified, 'internal_acceptance_complete': complete,
            'checks': states, 'failed_checks': [n for n, v in states.items() if v == 'fail'],
            'blocked_checks': [n for n, v in states.items() if v == 'blocked'],
            'unperformed_checks': [n for n, v in states.items() if v == 'unperformed'],
            'requires_independent_review': True,
            'last_event_sha256': events[-1]['event_sha256'] if events else None,
            'warning': 'Internal candidates do not enable production verified metadata. Local evidence is not a signed attestation.'}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)
    create = sub.add_parser('initialize')
    create.add_argument('--root', type=Path, required=True)
    create.add_argument('--artifact', type=Path, required=True)
    create.add_argument('--automation', required=True)
    create.add_argument('--version', required=True)
    create.add_argument('--os', choices=['windows', 'macos'], required=True)
    create.add_argument('--arch', choices=['x64', 'arm64'], required=True)
    create.add_argument('--expected-signer', default='')
    create.add_argument('--channel', choices=['internal', 'production'], default='internal')
    record = sub.add_parser('record')
    record.add_argument('--root', type=Path, required=True)
    record.add_argument('--check', choices=sorted(CHECKS), required=True)
    record.add_argument('--status', choices=['pass', 'fail', 'blocked'], required=True)
    record.add_argument('--observer', required=True)
    record.add_argument('--observed-outcome', required=True)
    record.add_argument('--evidence', action='append', required=True)
    validate = sub.add_parser('check')
    validate.add_argument('--root', type=Path, required=True)
    validate.add_argument('--artifact', type=Path, required=True)
    validate.add_argument('--verify-signature', action='store_true')
    args = p.parse_args(argv)
    try:
        if args.action == 'initialize':
            result = init(args.root, args.artifact, args.automation, args.version, args.os, args.arch, args.expected_signer, args.channel)
        elif args.action == 'record':
            result = append(args.root, args.check, args.status, args.observer, args.observed_outcome, args.evidence)
        else:
            result = check(args.root, args.artifact, verify_native=args.verify_signature)
        print(json.dumps(result, indent=2))
        return 1 if args.action == 'check' and result['channel'] == 'production' and not result['qualified'] else 0
    except (QualificationError, ValueError, KeyError, OSError) as exc:
        print(json.dumps({'qualified': False, 'error': str(exc)}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
