"""Trigger computation (SPEC §12): event-driven and on-demand starts without any new server.

Three sources produce entries in ``triggers.json`` (published next to the manifest; endpoints with a ``poll`` slot read it
and consume unseen ids addressed to them):

1. manifest ``triggers:`` rules matched against recently finished runs (``on_automation`` + ``on_status``)
2. ``trigger`` events emitted by payloads via ``wrapper.emit_trigger()``
3. operator requests: ``requests/*.json`` ``{automation, slot, params, requested_by}`` (written by the admin-panel pipeline)

Ids are stable hashes, so recomputing is idempotent. Chains are depth-limited to stop A->B->A loops. Entries older than
7 days are pruned.
"""
from __future__ import annotations

import json
import hashlib
import re
from datetime import datetime, timedelta
from pathlib import Path

from .common import fingerprint, iso, parse_iso, read_json, write_json
from . import analytics
from .validate import NAME_RE

MAX_CHAIN_DEPTH = 3
RETENTION = timedelta(days=7)
RUN_WINDOW = timedelta(hours=24)


def _safe_params(params) -> bool:
    """Params from run telemetry: a small flat object of scalars (no nesting, no oversized strings)."""
    if not isinstance(params, dict) or len(params) > 20:
        return False
    return all(isinstance(k, str) and len(k) <= 64 and (v is None or isinstance(v, (bool, int, float)) or (isinstance(v, str) and len(v) <= 200))
               for k, v in params.items())


def _entry(automation, slot, params, now, source, depth, **extra) -> dict:
    return {"id": None, "automation": automation, "slot": slot, "params": params or {}, "created_at": iso(now),
            "source": source, "depth": depth, **extra}


def _pipeline_definition(manifest, name):
    if (manifest.get('fleet') or {}).get('paused'):
        return None
    definition = (manifest.get('pipelines') or {}).get(name)
    if not isinstance(definition, dict) or definition.get('model') != 'event-chain' or definition.get('enabled') is not True:
        return None
    steps = definition.get('steps')
    if not isinstance(steps, list) or not 2 <= len(steps) <= 4 or not all(isinstance(s, dict) for s in steps):
        return None
    if len({s.get('automation') for s in steps}) != len(steps):
        return None
    rings = {s.get('ring') for s in steps}
    if len(rings) != 1 or not rings <= {'dev', 'pilot', 'broad'}:
        return None
    for step in steps:
        entry = (manifest.get('automations') or {}).get(step.get('automation')) or {}
        poll = [s.get('id') for s in (entry.get('schedule') or {}).get('slots', []) if isinstance(s, dict) and s.get('type') == 'poll']
        if entry.get('status') != 'active' or not (entry.get('rings') or {}).get(step.get('ring')) or step.get('slot') not in poll or not _safe_params(step.get('params', {})):
            return None
        if step.get('on_status', 'success') not in {'success', 'failed', 'partial', 'any'}:
            return None
    return definition


def _pipeline_digest(manifest, name):
    from wrapper_core.manifest import pipeline_digest
    return pipeline_digest(manifest, name)


def compute(existing: dict | list | None, data: analytics.Data, manifest: dict, now: datetime,
            requests_dir: str | Path | None = None) -> tuple[dict, dict]:
    """Return (triggers_doc, stats). ``existing`` is the previously published document (or list)."""
    items = (existing.get("triggers") if isinstance(existing, dict) else existing) or []
    by_id = {t["id"]: t for t in items if isinstance(t, dict) and t.get("id")}
    autos = manifest.get("automations") or {}
    stats = {"added": 0, "pruned": 0, "ignored_requests": [], "depth_limited": 0, "skipped_malformed": 0, "rejected_events": 0}

    def add(t: dict, key_parts: tuple) -> None:
        t["id"] = fingerprint(*key_parts)
        if t["id"] in by_id:
            return
        by_id[t["id"]] = t
        stats["added"] += 1

    def depth_of(run: dict) -> int:
        tid = run.get("trigger_id")
        return int((by_id.get(tid) or {}).get("depth", 0)) if tid else 0

    window_start = now - RUN_WINDOW
    def process(run: dict) -> None:
        if analytics._end(run) < window_start or run["status"] in ("halted_paused", "skipped_maintenance", "cancelled"):
            return
        depth = depth_of(run) + 1
        # Named chains require explicit operator lineage. Ordinary runs never start a pipeline.
        parent = by_id.get(run.get('trigger_id')) or {}
        pipeline_name = run.get('pipeline')
        if pipeline_name and parent.get('pipeline') == pipeline_name:
            definition = _pipeline_definition(manifest, pipeline_name)
            step_index = run.get('pipeline_step')
            lineage = ('pipeline', 'pipeline_run', 'pipeline_step', 'pipeline_digest')
            if (definition and type(step_index) is int and 0 <= step_index < len(definition['steps'])
                    and all(run.get(k) == parent.get(k) for k in lineage)
                    and isinstance(run.get('pipeline_run'), str) and re.fullmatch(r'[0-9a-f]{32}', run['pipeline_run'])
                    and run.get('pipeline_digest') == _pipeline_digest(manifest, pipeline_name)
                    and now - RETENTION <= parse_iso(parent.get('created_at')) <= now + timedelta(minutes=5)):
                steps = definition['steps']
                current = steps[step_index]
                if (run.get('automation') == current['automation'] and run.get('slot') == current['slot']
                        and run.get('ring') == current['ring'] and parent.get('ring') == current['ring']
                        and current.get('on_status', 'success') in ('any', run.get('status'))
                        and step_index + 1 < len(steps) and depth <= MAX_CHAIN_DEPTH):
                    following = steps[step_index + 1]
                    add(_entry(following['automation'], following['slot'], dict(following.get('params') or {}),
                               now, 'pipeline:' + pipeline_name, step_index + 1,
                               pipeline=pipeline_name, pipeline_run=run['pipeline_run'], pipeline_step=step_index + 1,
                               pipeline_digest=run['pipeline_digest'], ring=current['ring'], source_run_id=run['run_id']),
                        ('pipeline', pipeline_name, run['pipeline_run'], step_index + 1, run['pipeline_digest']))
        # 1. manifest rules
        for target, entry in autos.items():
            for i, rule in enumerate((entry or {}).get("triggers") or []):
                if rule.get("on_automation") != run["automation"] or str(rule.get("on_status", "success")) != run["status"]:
                    continue
                if (entry or {}).get("status") == "paused":
                    continue
                if depth > MAX_CHAIN_DEPTH:
                    stats["depth_limited"] += 1
                    continue
                add(_entry(target, rule.get("slot", "poll"), dict(rule.get("params") or {}), now,
                           f"rule:{run['automation']}:{run['run_id']}", depth, source_run_id=run["run_id"]),
                    ("rule", target, run["run_id"], i))
        # 2. payload-emitted events. Run telemetry is attacker-authored, so an emitted trigger may only carry plain scalar params
        for ev in run.get("events", []):
            if ev.get("event") != "trigger":
                continue
            d = ev.get("data") or {}
            target = d.get("target")
            if target not in autos or run["status"] not in ("success", "partial"):
                continue
            params, slot = d.get("params") or {}, d.get("slot", "poll")
            if not _safe_params(params) or not isinstance(slot, str) or not NAME_RE.match(slot):
                stats["rejected_events"] = stats.get("rejected_events", 0) + 1
                continue
            if depth > MAX_CHAIN_DEPTH:
                stats["depth_limited"] += 1
                continue
            add(_entry(target, slot, dict(params), now, f"event:{run['automation']}:{run['run_id']}",
                       depth, source_run_id=run["run_id"], reason=str(d.get("reason", ""))[:200]),
                ("event", target, run["run_id"], ev.get("ts"), json.dumps(params, sort_keys=True)))

    for run in data.runs:
        try:
            process(run)
        except Exception:  # noqa: BLE001 - one malformed run must not stop trigger evaluation
            stats["skipped_malformed"] = stats.get("skipped_malformed", 0) + 1

    # 3. operator requests
    if requests_dir and Path(requests_dir).exists():
        for f in sorted(Path(requests_dir).glob("*.json")):
            if datetime.fromtimestamp(f.stat().st_mtime, tz=now.tzinfo) < now - RETENTION:
                continue  # stale request file: never resurrect a pruned trigger
            try:
                req = json.loads(f.read_text(encoding="utf-8"))
                if not isinstance(req, dict) or req.get("automation") not in autos:
                    raise ValueError("unknown automation")
                if not isinstance(req.get("params", {}), dict):
                    raise ValueError("params must be an object")
            except (ValueError, OSError) as exc:
                stats["ignored_requests"].append({"file": f.name, "reason": str(exc)})
                continue
            lineage = {}
            if 'pipeline' in req:
                definition = _pipeline_definition(manifest, req.get('pipeline'))
                first = (definition or {}).get('steps', [{}])[0]
                if (not definition or req.get('pipeline_step') != 0
                        or req.get('pipeline_digest') != _pipeline_digest(manifest, req.get('pipeline'))
                        or not isinstance(req.get('pipeline_run'), str) or not re.fullmatch(r'[0-9a-f]{32}', req['pipeline_run'])
                        or req['automation'] != first.get('automation') or req.get('slot') != first.get('slot')
                        or req.get('ring') != first.get('ring')):
                    stats['ignored_requests'].append({'file': f.name, 'reason': 'invalid pipeline lineage'})
                    continue
                lineage = {k: req[k] for k in ('pipeline', 'pipeline_run', 'pipeline_step', 'pipeline_digest', 'ring')}
            add(_entry(req["automation"], req.get("slot", "poll"), req.get("params") or {}, now,
                       f"operator:{req.get('requested_by', 'unknown')}", 0 if lineage else 1, requested_by=req.get("requested_by"), **lineage),
                ("operator", f.name, f.read_bytes().hex()))

    cutoff = now - RETENTION
    kept = {}
    for tid, t in by_id.items():
        try:
            if parse_iso(t["created_at"]) < cutoff:
                stats["pruned"] += 1
                continue
        except (KeyError, ValueError):
            stats["pruned"] += 1
            continue
        kept[tid] = t
    doc = {"schema_version": 1, "generated_at": iso(now),
           "triggers": sorted(kept.values(), key=lambda t: (t["created_at"], t["id"]))}
    return doc, stats


def run(data: analytics.Data, manifest: dict, now: datetime, out_path: str | Path, requests_dir=None) -> dict:
    existing = read_json(out_path, None)
    doc, stats = compute(existing, data, manifest, now, requests_dir)
    write_json(out_path, doc)
    stats["total"] = len(doc["triggers"])
    return stats
