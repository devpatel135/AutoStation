from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[1] / 'wrapper-core'))
from wrapper_core.testing import run_payload


def test_portable_payload_runs_through_existing_lifecycle():
    result = run_payload(ROOT)
    assert result.exit_code == 0
    assert result.record['status'] == 'success'
    assert result.record['result']['healthy'] is True
    assert result.record['items']['success'] == 1
