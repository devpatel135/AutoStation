"""Compare-and-swap checkpoint of the existing protected triggers branch.

A changed branch aborts publication. There is no force push and no retry that could
silently merge operator requests or a newer projection over an older computation.
"""
from __future__ import annotations
import base64
import json
import re
from .ops import OpError
from .ci_ops import TRIGGERS_BRANCH


def checkpoint_github(api, expected_head, path, document):
    if not isinstance(expected_head, str) or not re.fullmatch(r'[0-9a-f]{40,64}', expected_head):
        raise OpError('Checkpoint requires the exact checked-out protected branch SHA')
    if api._branch_sha(TRIGGERS_BRANCH) != expected_head:
        raise OpError('Protected triggers branch changed; recompute from the current checkpoint before publication')
    text = json.dumps(document, indent=2, sort_keys=True) + '\n'
    current = api.get_file(path, TRIGGERS_BRANCH)
    if current == text:
        return {'changed': False, 'head': expected_head}
    def call(method, endpoint, body=None):
        status, data = api.call(method, endpoint, body)
        if status >= 300 or not isinstance(data, dict):
            raise OpError('Protected checkpoint CAS failed; do not publish this computed feed')
        return data
    commit = call('GET', '/git/commits/' + expected_head)
    blob = call('POST', '/git/blobs', {'content':base64.b64encode(text.encode()).decode(), 'encoding':'base64'})
    tree = call('POST', '/git/trees', {'base_tree':commit['tree']['sha'], 'tree':[
        {'path':path, 'mode':'100644', 'type':'blob', 'sha':blob['sha']}]})
    new_commit = call('POST', '/git/commits', {'message':'registry: checkpoint pipeline run/step projection',
        'tree':tree['sha'], 'parents':[expected_head]})
    # The new commit descends only from expected_head. A concurrent branch update
    # makes this non-fast-forward, so GitHub refuses it without overwriting state.
    call('PATCH', '/git/refs/heads/' + TRIGGERS_BRANCH, {'sha':new_commit['sha'], 'force':False})
    return {'changed':True, 'head':new_commit['sha']}


def checkpoint_gitlab(api, expected_head, path, document):
    import urllib.parse
    if not isinstance(expected_head,str) or not re.fullmatch(r'[0-9a-f]{40,64}',expected_head):
        raise OpError('Checkpoint requires exact protected branch SHA')
    def call(method,endpoint,body=None):
        status,data=api.call(method,endpoint,body)
        if status>=300 or not isinstance(data,dict):
            raise OpError('Protected checkpoint CAS failed; do not publish this computed feed')
        return data
    branch='/repository/branches/'+TRIGGERS_BRANCH
    if call('GET',branch).get('commit',{}).get('id')!=expected_head:
        raise OpError('Protected triggers branch changed; recompute before publication')
    file=call('GET','/repository/files/'+urllib.parse.quote(path,safe='')+'?ref='+TRIGGERS_BRANCH)
    if call('GET',branch).get('commit',{}).get('id')!=expected_head:
        raise OpError('Protected triggers branch changed while reading checkpoint')
    text=json.dumps(document,indent=2,sort_keys=True)+'\n'
    if base64.b64decode(file['content']).decode()==text:
        return {'changed':False,'head':expected_head}
    result=call('POST','/repository/commits',{'branch':TRIGGERS_BRANCH,
        'commit_message':'registry: checkpoint pipeline run/step projection','actions':[{
        'action':'update','file_path':path,'content':text,'last_commit_id':file['last_commit_id']}]})
    return {'changed':True,'head':result['id']}


def project(manifest_path,document_path,*,archive=None,observations=None,now=None):
    from pathlib import Path
    from datetime import datetime,timezone
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'automation-logging'))
    try:
        from automation_logging import analytics,triggers,validate
    except ImportError as exc:
        raise OpError('Pipeline projection requires the existing automation-logging package on PYTHONPATH') from exc
    from . import store
    manifest=store.load_manifest(manifest_path)
    existing=store.load_triggers(document_path)
    now=now or datetime.now(timezone.utc)
    data=analytics.load_archive(archive,now) if archive else analytics.Data()
    if observations:
        source=Path(observations)
        if source.is_symlink() or source.stat().st_size>20_000_000:
            raise OpError('Pipeline observations must be a bounded regular JSON file')
        records=json.loads(source.read_text())
        if not isinstance(records,list) or len(records)>2000:
            raise OpError('Pipeline observations must contain at most 2000 run records')
        for record in records:
            error=validate.validate_record(record,'run')
            if error:
                raise OpError('Invalid pipeline observation: '+error)
        data.runs.extend(records)
    document,stats=triggers.compute(existing,data,manifest,now)
    old={key:value for key,value in existing.items() if key!='generated_at'}
    new={key:value for key,value in document.items() if key!='generated_at'}
    if old==new and 'generated_at' in existing:
        document['generated_at']=existing['generated_at']
    return document,stats
