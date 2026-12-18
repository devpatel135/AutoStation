"""Replay receipts belong in protected CI-only state, not endpoint-writable log branches."""
from __future__ import annotations
import contextlib,hashlib,json,sqlite3
from pathlib import Path
from wrapper_core.telemetry_identity import verify_record,message


@contextlib.contextmanager
def accepted(record,manifest,ring,kind,name,artifact_id,target,state):
    identity=verify_record(record,manifest,kind,name,artifact_id,ring)
    context=record['_telemetry']['context']
    body_hash=hashlib.sha256(message(record,context)).hexdigest()
    artifact=hashlib.sha256('/'.join((ring,kind,name,artifact_id)).encode()).hexdigest()
    device=hashlib.sha256(identity['device_id'].encode()).hexdigest()
    nonce=hashlib.sha256(identity['nonce'].encode()).hexdigest()
    state=Path(state);state.parent.mkdir(parents=True,exist_ok=True)
    if state.is_symlink():raise ValueError('Telemetry replay state must not be a symlink')
    db=sqlite3.connect(state,timeout=10,isolation_level=None)
    try:
        db.execute('CREATE TABLE IF NOT EXISTS receipts(device TEXT NOT NULL,nonce TEXT NOT NULL,artifact TEXT UNIQUE NOT NULL,digest TEXT NOT NULL,PRIMARY KEY(device,nonce))')
        db.execute('BEGIN IMMEDIATE')
        found=db.execute('SELECT device,nonce,artifact,digest FROM receipts WHERE (device=? AND nonce=?) OR artifact=?',
                         (device,nonce,artifact)).fetchone()
        expected=(device,nonce,artifact,body_hash)
        if found and tuple(found)!=expected:
            raise ValueError('Signed telemetry replay/identity collision refused')
        yield identity
        if found is None:db.execute('INSERT INTO receipts VALUES(?,?,?,?)',expected)
        db.commit()
    except BaseException:
        db.rollback();raise
    finally:db.close()
