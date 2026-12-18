"""Qualification integrity; native verifiers are mocked only for fixture artifacts."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qualification as q


@pytest.fixture
def candidate(tmp_path):
    artifact = tmp_path / 'automation-test-1.0.0-macos-arm64.dmg'
    artifact.write_bytes(b'fixture only: not a real signed installer')
    root = tmp_path / 'qualification'
    q.init(root, artifact, 'automation-test', '1.0.0', 'macos', 'arm64', 'ABC1234567', 'production')
    return root, artifact


def add_evidence(root):
    (root / 'evidence/install.log').write_text('Test fixture observation, not production evidence.\n')
    return ['install.log']


def test_internal_candidate_requires_no_signing_identity_or_native_probe(tmp_path):
    artifact = tmp_path / 'automation-test.dmg'
    artifact.write_bytes(b'unsigned test fixture')
    root = tmp_path / 'internal'
    q.init(root, artifact, 'automation-test', '1.0.0', 'macos', 'arm64')
    report = q.check(root, artifact, lambda *a, **k: pytest.fail('Internal status must not probe credentials or signatures'))
    assert report['candidate_status'] == 'internal-candidate'
    assert report['qualified'] is False and report['production_qualified'] is False
    assert set(report['unperformed_checks']) == set(q.CHECKS) | {'native-signature'}
    assert q.main(['check', '--root', str(root), '--artifact', str(artifact)]) == 0


def test_production_identity_and_no_reset(candidate):
    root, artifact = candidate
    assert q.load(root)['identity']['artifact']['sha256'] == q.file_digest(artifact)[0]
    with pytest.raises(q.QualificationError, match='already exists'):
        q.init(root, artifact, 'automation-test', '1.0.0', 'macos', 'arm64')


def test_concrete_observation_and_nonempty_files_required(candidate):
    root, _ = candidate
    files = add_evidence(root)
    with pytest.raises(q.QualificationError, match='observed outcome'):
        q.append(root, 'acceptance01', 'pass', 'Observer', 'ok', files)
    with pytest.raises(q.QualificationError, match='Attach'):
        q.append(root, 'acceptance01', 'pass', 'Observer', 'Concrete fixture observation.', [])
    with pytest.raises(q.QualificationError, match='manually'):
        q.append(root, 'native-signature', 'pass', 'Observer', 'Concrete fixture observation.', files)
    q.append(root, 'acceptance01', 'blocked', 'Observer', 'No clean independent machine was available.', files)
    assert q.ledger(root)[1][0]['status'] == 'blocked'


def test_file_editing_and_escape_rejected(candidate):
    root, _ = candidate
    files = add_evidence(root)
    q.append(root, 'acceptance01', 'pass', 'Observer', 'Observed fixture install behavior.', files)
    (root / 'evidence/install.log').write_text('changed after event')
    with pytest.raises(q.QualificationError, match='bytes changed'):
        q.ledger(root)
    for value in ('../elsewhere', '/etc/passwd', 'a/../../b', 'C:\\secret'):
        with pytest.raises(q.QualificationError): q.safe_relative(value)


def test_symlink_parent_rejected(candidate, tmp_path):
    root, _ = candidate
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'log').write_text('not inside the evidence directory')
    try: (root / 'evidence/link').symlink_to(outside, target_is_directory=True)
    except OSError: pytest.skip('Symlinks unavailable')
    with pytest.raises(q.QualificationError, match='Symlinks'):
        q.append(root, 'acceptance01', 'pass', 'Observer', 'Observed fixture install behavior.', ['link/log'])


def test_modified_event_detected(candidate):
    root, _ = candidate
    q.append(root, 'acceptance01', 'pass', 'Observer', 'Observed fixture install behavior.', add_evidence(root))
    event = root / 'events/000001.json'
    event.chmod(0o600)
    data = json.loads(event.read_text()); data['status'] = 'fail'; event.write_text(json.dumps(data))
    with pytest.raises(q.QualificationError, match='hash chain'): q.ledger(root)


def test_complete_observer_checks_cannot_override_failed_native_signature(candidate):
    root, artifact = candidate
    for name in q.CHECKS:
        q.append(root, name, 'pass', 'Fixture observer', 'Test-only observed result, never production evidence.', add_evidence(root))
    calls = []
    def rejected(command, **kw):
        calls.append(command)
        return SimpleNamespace(returncode=1, stdout='', stderr='fixture unsigned artifact rejected')
    report = q.check(root, artifact, rejected, 'Darwin', 'arm64')
    assert not report['qualified'] and report['failed_checks'] == ['native-signature']
    assert len(calls) == 2 and calls[0][0] == '/usr/bin/codesign' and calls[1][0] == '/usr/sbin/spctl'
    assert 'ABC1234567' in calls[0][calls[0].index('-R') + 1]


def test_wrong_host_or_modified_artifact_fail_before_native_commands(candidate):
    root, artifact = candidate
    forbidden = lambda *a, **k: pytest.fail('Unexpected native command')
    with pytest.raises(q.QualificationError, match='exact advertised'):
        q.check(root, artifact, forbidden, 'Windows', 'x64')
    artifact.write_bytes(b'changed')
    with pytest.raises(q.QualificationError, match='differs'):
        q.check(root, artifact, forbidden, 'Darwin', 'arm64')


def test_native_success_without_acceptance_never_qualifies(candidate):
    root, artifact = candidate
    result = q.check(root, artifact, lambda *a, **k: SimpleNamespace(returncode=0, stdout='fixture success', stderr=''), 'Darwin', 'arm64')
    assert not result['qualified'] and set(result['unperformed_checks']) == set(q.CHECKS)


def test_windows_uses_authenticode_and_expected_publisher(tmp_path):
    artifact = tmp_path / 'automation-test.exe'; artifact.write_bytes(b'unsigned fixture')
    root = tmp_path / 'win'
    q.init(root, artifact, 'automation-test', '1.0.0', 'windows', 'x64', 'A' * 40, 'production')
    calls = []
    def rejected(command, **kw):
        calls.append((command, kw)); return SimpleNamespace(returncode=1, stdout='fixture only', stderr='unsigned')
    assert not q.verify_signature(root, artifact, rejected, 'Windows', 'AMD64')
    command, options = calls[0]
    assert command[0] == 'powershell.exe' and 'Get-AuthenticodeSignature' in command[-1]
    assert str(artifact) not in command[-1]
    assert options['env']['AUTOSTATION_QUAL_SIGNER'] == 'A' * 40


def test_malformed_candidate_and_event_schemas_fail_controlled(candidate):
    root, _ = candidate
    path = root / 'candidate.json'
    original = path.read_text(); path.chmod(0o600); path.write_text('[]')
    with pytest.raises(q.QualificationError, match='schema'): q.load(root)
    path.write_text(original)
    (root / 'events/000001.json').write_text('[]')
    with pytest.raises(q.QualificationError, match='schema'): q.ledger(root)


def test_unhashable_event_fields_fail_controlled(candidate):
    root, _ = candidate
    q.append(root, 'acceptance01', 'blocked', 'Observer', 'No clean native machine available for this fixture.', add_evidence(root))
    path = root / 'events/000001.json'
    event = json.loads(path.read_text()); event.pop('event_sha256'); event['status'] = []
    event['event_sha256'] = q.checksum(event)
    path.chmod(0o600); path.write_text(json.dumps(event))
    with pytest.raises(q.QualificationError, match='outcome'): q.ledger(root)
