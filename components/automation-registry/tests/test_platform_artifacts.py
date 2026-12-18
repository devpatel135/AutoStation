import copy
import hashlib
import pytest
from registry import checks


def record(manifest):
    return manifest['components']['execution-framework']['versions']['0.1.0']


def add(manifest, key='macos-arm64', url='artifacts/framework-mac.zip', sha='a' * 64):
    record(manifest)['platform_artifacts'] = {key: {'url': url, 'sha256': sha}}


def test_legacy_version_records_still_validate(manifest):
    assert checks.validate_all(manifest).ok


def test_valid_architecture_variants_validate(manifest):
    add(manifest)
    record(manifest)['platform_artifacts']['windows-x64'] = {'url': 'https://example.com/releases/framework.zip', 'sha256': 'b' * 64}
    assert checks.validate_all(manifest).ok


@pytest.mark.parametrize('key,url,sha', [
    ('linux-x64', 'artifacts/fw.zip', 'a' * 64),
    ('macos-arm64', '../escape.zip', 'a' * 64),
    ('macos-arm64', '/absolute.zip', 'a' * 64),
    ('macos-arm64', 'artifacts\\escape.zip', 'a' * 64),
    ('macos-arm64', 'artifacts/%2e%2e/escape.zip', 'a' * 64),
    ('macos-arm64', 'https://' + 'user:password' + '@example.com/fw.zip', 'a' * 64),
    ('macos-arm64', 'http://example.com/fw.zip', 'a' * 64),
    ('macos-arm64', 'https://example.com/../fw.zip', 'a' * 64),
    ('macos-arm64', 'https://example.com:444/fw.zip', 'a' * 64),
    ('macos-arm64', 'artifacts/fw.zip', 'wrong'),
    ('macos-arm64', 'artifacts/fw.zip', '0' * 64),
])
def test_invalid_platform_artifact_metadata_is_refused(manifest, key, url, sha):
    add(manifest, key, url, sha)
    assert checks.validate_all(manifest).errors


@pytest.mark.parametrize('value', [{}, [], {'macos-arm64': {}}, {'macos-arm64': {'url': 'fw.zip', 'sha256': 'a'*64, 'extra': True}}])
def test_bad_map_shape_and_fields_refused(manifest, value):
    record(manifest)['platform_artifacts'] = value
    assert checks.validate_all(manifest).errors


def test_variant_local_hash_and_containment_verified(manifest, tmp_path):
    path = tmp_path / 'artifacts' / 'framework-mac.zip'
    path.parent.mkdir()
    path.write_bytes(b'mac runtime bytes')
    add(manifest, sha=hashlib.sha256(path.read_bytes()).hexdigest())
    report = checks.validate_all(manifest, artifacts_dir=tmp_path)
    assert not any('platform macos-arm64' in error for error in report.errors)
    path.write_bytes(b'tampered')
    report = checks.validate_all(manifest, artifacts_dir=tmp_path)
    assert any('platform macos-arm64: sha256 mismatch' in error for error in report.errors)


def test_variant_symlink_cannot_escape_artifact_root(manifest, tmp_path):
    external = tmp_path / 'external.zip'
    external.write_bytes(b'external')
    root = tmp_path / 'registry'
    root.mkdir()
    link = root / 'fw.zip'
    try:
        link.symlink_to(external)
    except (OSError, NotImplementedError):
        pytest.skip('symlink unavailable')
    add(manifest, url='fw.zip', sha=hashlib.sha256(external.read_bytes()).hexdigest())
    report = checks.validate_all(manifest, artifacts_dir=root)
    assert any('platform macos-arm64: artifact escapes' in error for error in report.errors)
