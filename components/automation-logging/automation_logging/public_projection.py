"""Safe aggregate projection shared by the existing GitHub and GitLab publishers."""
from __future__ import annotations
import html,json
from datetime import datetime,timezone
from pathlib import Path

def aggregate(archive,manifest,policy,now=None):
    from automation_logging import analytics
    now=now or datetime.now(timezone.utc)
    data=analytics.load_archive(archive,now,policy['retention_days'])
    counts={s:0 for s in ('success','partial','failed','hung','self_heal_failed','cancelled','halted_paused','skipped_maintenance')}
    verified,latest=0,None
    try: from wrapper_core.telemetry_identity import verify_run
    except ImportError: verify_run=lambda record,manifest:False
    for record in data.runs:
        if record.get('status') in counts: counts[record['status']]+=1
        verified+=int(bool(verify_run(record,manifest)))
        try:
            observed=datetime.fromisoformat(record['started_at'].replace('Z','+00:00')).astimezone(timezone.utc)
            latest=observed if latest is None or observed>latest else latest
        except (ValueError,TypeError,KeyError): pass
    return {'schema_version':1,'telemetry':'aggregate','runs':sum(counts.values()),'statuses':counts,
            'authenticated_runs':verified,'advisory_runs':len(data.runs)-verified,
            'last_reported_hour':latest.replace(minute=0,second=0,microsecond=0).isoformat() if latest else None,
            'freshness':'unknown' if latest is None else 'stale' if (now-latest).total_seconds()>129600 else 'recent',
            'retention_days':policy['retention_days']}


def publish(archive,manifest,out,days=30,now=None):
    if type(days) is not int or not 1<=days<=365: raise ValueError('Invalid retention')
    out=Path(out)
    if out.is_symlink(): raise ValueError('Publication output cannot be a symlink')
    if out.exists() and any(p.name not in {'triggers.json','.autostation-aggregate','publication.json','index.html'} for p in out.iterdir()):
        raise ValueError('Publication output contains non-aggregate files; use a fresh directory')
    if out.exists() and any(p.is_symlink() or not p.is_file() for p in out.iterdir()):
        raise ValueError('Publication files must be regular files, without symlinks')
    out.mkdir(parents=True,exist_ok=True)
    control=out/'triggers.json'
    if control.is_file():
        from wrapper_core.pipelines import validate_control
        validate_control(manifest,json.loads(control.read_text()))
    summary=aggregate(archive,manifest,{'retention_days':days},now)
    from .dashboard import CSS
    # The existing dashboard visual theme; no operational strings or script data.
    body='<h1>AutoStation public aggregate</h1><p>Detailed operational data is available only through approved private access.</p>'
    body+='<p>'+str(summary['runs'])+' runs; '+str(summary['authenticated_runs'])+' authenticated; freshness '+summary['freshness']+'.</p>'
    body+='<ul>'+''.join('<li>'+html.escape(key)+': '+str(value)+'</li>' for key,value in summary['statuses'].items())+'</ul>'
    page='<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src '+chr(39)+'none'+chr(39)+'; style-src '+chr(39)+'unsafe-inline'+chr(39)+'; base-uri '+chr(39)+'none'+chr(39)+'"><title>AutoStation aggregate</title><style>'+CSS+'</style></head><body>'+body+'</body></html>'
    (out/'index.html').write_text(page,encoding='utf-8')
    (out/'publication.json').write_text(json.dumps(summary,sort_keys=True)+'\n')
    (out/'.autostation-aggregate').write_text('Public aggregate only\n')
    return {'published':'aggregate','runs':summary['runs']}
