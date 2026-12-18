"""Both provider publishers expose only explicit aggregate fields."""
import json
import pytest
from automation_logging import sample, public_projection
from automation_logging.pipeline import load_manifest


def test_aggregate_drops_all_business_fields(tmp_path):
    data=tmp_path/'data'; sample.write(data,None,2,3)
    for path in (data/'archive/run').rglob('*.json'):
        record=json.loads(path.read_text())
        record.update(host='PRIVATE-HOST-SENTINEL', user_hash='PRIVATE-USER-SENTINEL', params={'customer':'PRIVATE-PARAM-SENTINEL'},result={'value':'PRIVATE-RESULT-SENTINEL'})
        path.write_text(json.dumps(record))
    out=tmp_path/'public';out.mkdir()
    control=out/'triggers.json';control.write_text('{"triggers":[]}')
    result=public_projection.publish(data/'archive',load_manifest(data/'manifest.yaml'),out)
    assert result['runs']>0
    assert control.read_text()=='{"triggers":[]}'
    for path in out.iterdir():
        assert b'PRIVATE-' not in path.read_bytes()
    summary=json.loads((out/'publication.json').read_text())
    assert summary['advisory_runs']>0 and summary['authenticated_runs']==0
    assert 'default-src' in (out/'index.html').read_text()


def test_rejects_existing_detailed_files(tmp_path):
    (tmp_path/'report.json').write_text('private')
    with pytest.raises(ValueError,match='non-aggregate'):
        public_projection.publish(tmp_path,{},tmp_path)


def test_rejects_symlink_output_files(tmp_path):
    outside=tmp_path/'outside';outside.write_text('preserve')
    out=tmp_path/'public';out.mkdir();(out/'index.html').symlink_to(outside)
    with pytest.raises(ValueError,match='symlink'):
        public_projection.publish(tmp_path,{},out)
    assert outside.read_text()=='preserve'


@pytest.mark.parametrize('days',[True,0,366])
def test_invalid_retention(tmp_path,days):
    with pytest.raises(ValueError): public_projection.publish(tmp_path,{},tmp_path/'public',days)
