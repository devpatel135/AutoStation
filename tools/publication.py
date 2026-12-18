"""Public Pages telemetry boundary; detailed views require a local private preview."""
from __future__ import annotations
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
DEFAULT = {'schema_version':1,'telemetry':'none','retention_days':30}
SENSITIVE = re.compile(r'password|passwd|secret|authorization|cookie|(?:^|_)token(?:$|_)|api.?key',re.I)


def load(path=None):
    if path is None or not Path(path).exists(): return dict(DEFAULT)
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>16000: raise ValueError('Unsafe publication policy')
    data=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data,dict) or set(data)!=set(DEFAULT) or type(data['schema_version']) is not int or data['schema_version']!=1: raise ValueError('Invalid publication policy schema')
    if not isinstance(data['telemetry'],str) or data['telemetry'] not in ('none','aggregate'): raise ValueError('Public Pages supports none/aggregate telemetry; use local private views for details')
    if type(data['retention_days']) is not int or not 1<=data['retention_days']<=365: raise ValueError('Invalid retention period')
    return data


def permit_preview(requested):
    if type(requested) is not bool: raise ValueError('local_preview must be boolean')
    if requested and (os.environ.get('GITHUB_ACTIONS')=='true' or os.environ.get('GITLAB_CI')=='true'): raise ValueError('Detailed local previews are forbidden in publishing CI')
    return requested


def aggregate(archive,manifest,policy,now=None):
    from automation_logging.public_projection import aggregate as shared_aggregate
    return shared_aggregate(archive,manifest,policy,now)


def validate_control(manifest,document):
    from wrapper_core.pipelines import validate_control as shared_validate
    return shared_validate(manifest,document)


def note(summary,local=False):
    if local: return '<p class="warnbox" role="note"><b>LOCAL PRIVATE PREVIEW.</b> Contains operational detail. Do not upload or publish this build.</p>'
    if summary.get('telemetry')!='aggregate': return '<p class="advisory" role="note"><b>Operational details withheld.</b> Public policy exposes no live telemetry. Use the local private companion with provider access.</p>'
    return ('<p class="advisory" role="note"><b>Public aggregate only.</b> '+str(summary['runs'])+' runs; '+str(summary['authenticated_runs'])+' authenticated, '+str(summary['advisory_runs'])+' advisory. Freshness: '+summary['freshness']+'. Host, user, parameters, outputs and evidence are withheld. Open the local private companion for details.</p>')
