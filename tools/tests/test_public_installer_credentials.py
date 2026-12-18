"""Public installer pipeline must never inject a reusable shared logging/read credential."""
from pathlib import Path

def test_public_installer_workflow_has_no_embedded_upload_or_registry_secret():
    root=Path(__file__).resolve().parents[2]
    source=(root/'.github/workflows/installer-dev.yml').read_text()
    for forbidden in ('secrets.LOGGING_TOKEN','secrets.REGISTRY_READ_TOKEN','secrets.REGISTRY_TOKEN','LOG_TOKEN_SET'):
        assert forbidden not in source
    assert 'LOG="local"' in source
    assert 'Public installers must default to local logging' in source
    assert 'must never embed a logging credential' in source
