import copy
import pytest
from registry import device_policy as devices, ops


def manifest():
    return {'automations':{'automation-test':{}},'operator_access':{'enforced':True}}


def parameters():
    return {'public_key':'a'*64,'host':'sha256-'+'c'*64,'automations':['automation-test'],'rings':['dev']}


def test_public_enrollment_rotation_revocation_are_reviewed_and_immutable():
    m=manifest();devices.apply(m,'device-enroll','device-one','Enroll test machine',parameters())
    assert not devices.validate(m)
    assert m['telemetry']['devices']['device-one']['status']=='active'
    before=copy.deepcopy(m)
    with pytest.raises(ops.OpError,match='immutable'):devices.apply(m,'device-enroll','device-one','Replace',parameters())
    assert m==before
    rotated=parameters();rotated['public_key']='b'*64
    devices.apply(m,'device-enroll','device-two','Overlap keys',rotated)
    devices.apply(m,'device-revoke','device-one','Retire old key',{})
    assert m['telemetry']['devices']['device-one']['status']=='revoked'
    assert m['telemetry']['devices']['device-two']['status']=='active'


@pytest.mark.parametrize('patch',[{'public_key':'PRIVATE'}, {'host':'bad/host'}, {'automations':['other']}, {'automations':['automation-test']*2}, {'rings':['bogus']}, {'rings':True}, {'private_key':'never-allowed'}])
def test_invalid_enrollment_never_mutates_source(patch):
    m=manifest();before=copy.deepcopy(m);args=parameters();args.update(patch)
    with pytest.raises(ops.OpError):devices.apply(m,'device-enroll','device-one','Enroll',args)
    assert m==before


def test_enrollment_cannot_use_legacy_unscoped_operator_permissions():
    m=manifest();m['operator_access']['enforced']=False
    with pytest.raises(ops.OpError,match='enforced'):devices.apply(m,'device-enroll','device-one','Enroll',parameters())


def test_same_key_cannot_bypass_revocation_by_new_identifier():
    m=manifest();devices.apply(m,'device-enroll','device-one','Enroll',parameters())
    devices.apply(m,'device-revoke','device-one','Retire',{})
    with pytest.raises(ops.OpError,match='unique'):devices.apply(m,'device-enroll','device-two','Reuse',parameters())
