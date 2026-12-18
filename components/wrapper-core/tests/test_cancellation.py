import json
import time
from datetime import timedelta
from types import SimpleNamespace
import pytest
from wrapper_core import cancellation, ed25519, miniyaml, runner, trust
from wrapper_core.util import iso, utcnow


def value(run_id='run-1'):
    now = utcnow()
    return {'run_id':run_id,'requested_at':iso(now),'expires_at':iso(now+timedelta(minutes=10)),'reason':'Operator stop'}


@pytest.mark.parametrize('change', [{'run_id':'../outside'}, {'run_id':None}, {'reason':'bad\nreason'}, {'reason':''}, {'expires_at':'bad'}, {'extra':True}])
def test_invalid_control_rejected(change):
    item=value();item.update(change)
    with pytest.raises(ValueError):cancellation.validate(item)


def test_exact_local_run_expiry_and_later_runs(paths):
    cancellation.request(paths,'auto-a','run-1','Stop safely')
    assert cancellation.Monitor(paths,'auto-a','run-1',{}).poll()
    assert not cancellation.Monitor(paths,'auto-a','run-2',{}).poll()
    item=value();item['requested_at']=iso(utcnow()-timedelta(hours=2));item['expires_at']=iso(utcnow()-timedelta(minutes=90))
    (paths.state/'cancellations/auto-a.json').write_text(json.dumps(item))
    assert not cancellation.Monitor(paths,'auto-a','run-1',{}).poll()


def test_unsigned_remote_never_fetches_or_cancels(paths,monkeypatch):
    monkeypatch.setattr(cancellation.selfheal,'fetch_bytes',lambda *a,**k:pytest.fail('unsigned remote must not be queried'))
    assert not cancellation.Monitor(paths,'auto-a','run-1',{'registry_url':'https://example.com'}).poll()


def test_real_signature_exact_identity_and_rejected_signature(paths,monkeypatch):
    seed=bytes(range(32));pub=ed25519.keypair_from_seed(seed)[1].hex()
    manifest={'schema_version':1,'automations':{'auto-a':{'cancellation':value()}}}
    raw=miniyaml.dumps(manifest).encode()
    signature=json.dumps(trust.make_sig_doc(raw,seed,iso(utcnow()))).encode()
    calls=[]
    def fetch(location,*args,**kwargs):
        calls.append((location,kwargs))
        return signature if location.endswith('.sig') else raw
    monkeypatch.setattr(cancellation.selfheal,'fetch_bytes',fetch)
    monkeypatch.setattr(cancellation.secrets,'get_registry_token',lambda paths:None)
    cfg={'registry_url':'https://example.com/registry','registry_pubkeys':pub}
    assert cancellation.Monitor(paths,'auto-a','run-1',cfg).poll()
    assert not cancellation.Monitor(paths,'auto-a','run-2',cfg).poll()
    assert all(kwargs['timeout_s']==2 and kwargs['retries']==1 for _,kwargs in calls)
    signature=b'{}'
    assert not cancellation.Monitor(paths,'auto-a','run-1',cfg).poll()


def test_remote_poll_rate_limited_and_offline_preserves_running_payload(paths,monkeypatch):
    pub=ed25519.keypair_from_seed(bytes(range(32)))[1].hex();attempts=[]
    def offline(*a,**k):attempts.append(True);raise OSError('offline')
    monkeypatch.setattr(cancellation.selfheal,'fetch_bytes',offline)
    monkeypatch.setattr(cancellation.secrets,'get_registry_token',lambda paths:None)
    monitor=cancellation.Monitor(paths,'auto-a','run-1',{'registry_url':'https://example.com','registry_pubkeys':pub},clock=lambda:1)
    assert not monitor.poll() and not monitor.poll() and len(attempts)==1


def test_real_payload_cancel_has_no_retry_or_remediation(registry,monkeypatch):
    from wrapper_core import __version__
    registry.add_component('wrapper-core',__version__)
    registry.add_component('execution-framework','0.1.0')
    code='''import os,time
from wrapper_core.cancellation import request
from wrapper_core.paths import Paths
request(Paths(),os.environ['AUTOMAGIX_AUTOMATION'],os.environ['AUTOMAGIX_RUN_ID'],'Test exact-run stop')
time.sleep(30)
'''
    registry.add_automation('auto-a','1.0.0',code)
    registry.save()
    monkeypatch.setattr(runner,'_remediate_and_retry',lambda *a,**k:pytest.fail('cancelled work must not restart'))
    start=time.monotonic()
    outcome=runner.run_automation('auto-a','daily')
    assert time.monotonic()-start<10
    assert outcome.exit_code==3 and outcome.record['status']=='cancelled'
    assert outcome.record['error']['type']=='OperatorCancelled'
    assert not any(e.get('event')=='retry_event' for e in outcome.record['events'])


def test_cancellation_interrupts_retry_wait(paths,monkeypatch):
    from wrapper_core.retry import RetryPolicy,Escalation
    context=SimpleNamespace(run_id='run-1')
    execution=runner._Execution(paths,context,'auto-a',{},paths.root,{},RetryPolicy(),{},0,None,None,{})
    def sleep(_):cancellation.request(paths,'auto-a','run-1','Stop pending retry')
    monkeypatch.setattr(runner,'_sleep',sleep)
    with pytest.raises(Escalation):execution._retry_sleep(60)
    assert execution.cancelled


def test_later_manual_remediation_does_not_restart_operator_cancelled_work(paths):
    from wrapper_core import remediation
    from wrapper_core.util import write_json
    write_json(paths.last_run_file('auto-a'), {'run_id':'20261218T120000Z-abcdef12','status':'cancelled'})
    assert remediation._latest_error(paths, 'auto-a') is None


def test_unconfirmed_termination_retains_hold_and_never_retries(paths, monkeypatch):
    import subprocess
    from wrapper_core.retry import RetryPolicy, Escalation
    class Process:
        pid = 999999
        def wait(self, timeout=None): raise subprocess.TimeoutExpired('fixture', timeout)
    directory = paths.runs / 'fixture'; directory.mkdir()
    context = SimpleNamespace(run_id='run-1', run_dir=directory)
    execution = runner._Execution(paths, context, 'auto-a', {'runtime':'python', 'entrypoint':'main.py'},
        paths.root, {}, RetryPolicy(), {}, time.monotonic(), None, None, {})
    answers = iter([False, True])
    execution.control.poll = lambda: next(answers)
    execution.control.reason = 'Stop'
    monkeypatch.setattr(runner.subprocess, 'Popen', lambda *a, **k: Process())
    monkeypatch.setattr(runner, '_kill_tree', lambda process: False)
    with pytest.raises(Escalation, match='unconfirmed'): execution._launch_once()
    assert execution.cancelled and execution.cancel_unconfirmed
    assert cancellation.hold_path(paths, 'auto-a').is_file()


def test_retained_cancellation_hold_blocks_later_execution(registry):
    from wrapper_core import __version__
    registry.add_component('wrapper-core', __version__)
    registry.add_component('execution-framework', '0.1.0')
    registry.add_automation('auto-a', '1.0.0', "raise RuntimeError('must not execute')")
    registry.save()
    from wrapper_core.paths import Paths
    paths = Paths().ensure()
    cancellation.mark_pending(paths, 'auto-a', 'earlier-run', 'Termination was not confirmed')
    outcome = runner.run_automation('auto-a', 'daily')
    assert outcome.record['status'] == 'halted_paused'
    assert 'cancellation hold' in outcome.record['halt_reason']
