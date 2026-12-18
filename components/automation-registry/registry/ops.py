"""Operator operations as pure functions over the manifest dict.

Each mutates the dict in place and returns an ``OpResult`` (summary + suggested MR title + history record). They never
touch the filesystem; ``cli`` validates and persists, and the admin panel generator applies them to a deep copy to
precompute exact diffs. Governance note: every one of these is meant to land through a merge request.
"""
from __future__ import annotations

import copy
import math
import re
import uuid
from datetime import timedelta
from wrapper_core.util import utcnow, iso
from wrapper_core import cancellation, manifest as wc_manifest
from dataclasses import dataclass, field

from wrapper_core import versions
from wrapper_core.paths import CLASSIFICATIONS, RINGS

from .store import now_iso

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
MAX_REASON = 300
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class OpError(Exception):
    """A refused operation (bad input or governance rule). The message is shown to the operator verbatim."""


@dataclass
class OpResult:
    action: str
    target: str
    summary: list[str]
    mr_title: str
    detail: str = ""
    manifest_changed: bool = True
    triggers_changed: bool = False
    extra: dict = field(default_factory=dict)


def clean_reason(reason: str | None, required: bool = False) -> str:
    r = re.sub(r"\s+", " ", (reason or "").strip())
    if required and not r:
        raise OpError("a --reason is required for this action (it is shown to users and kept in the history)")
    if len(r) > MAX_REASON:
        raise OpError(f"reason is too long ({len(r)} > {MAX_REASON} characters)")
    return r


def resolve(m: dict, name: str) -> tuple[str, dict]:
    comp = (m.get("components") or {}).get(name)
    auto = (m.get("automations") or {}).get(name)
    if comp is not None and auto is not None:
        raise OpError(f"{name!r} is both a component and an automation - rename one")
    if comp is not None:
        return "component", comp
    if auto is not None:
        return "automation", auto
    known = sorted(list(m.get("components") or {}) + list(m.get("automations") or {}))
    raise OpError(f"unknown component/automation {name!r}. Known: {', '.join(known) or '(none)'}")


def _need_automation(m: dict, name: str) -> dict:
    kind, entry = resolve(m, name)
    if kind != "automation":
        raise OpError(f"{name!r} is a component; this action applies to automations")
    return entry


def ring_order(m: dict) -> list[str]:
    rings = [r for r in RINGS if r in (m.get("rings") or RINGS)]
    return rings or list(RINGS)


def _sort_versions(entry: dict) -> None:
    vs = entry.get("versions") or {}
    entry["versions"] = {k: vs[k] for k in sorted(vs, key=versions.parse)}


# ---- add-version -----------------------------------------------------------------------------------
def add_version(m: dict, name: str, version: str, rec: dict, *, kind: str | None = None) -> OpResult:
    try:
        versions.parse(version)
    except ValueError:
        raise OpError(f"{version!r} is not a semantic version (expected e.g. 1.2.0)")
    k, entry = resolve(m, name) if kind is None else (kind, ((m.get("components") if kind == "component" else m.get("automations")) or {}).get(name))
    if entry is None:
        hint = " Run `new-automation` first so the catalog entry exists." if kind == "automation" else ""
        raise OpError(f"unknown {kind} {name!r}.{hint}")
    vs = entry.setdefault("versions", {})
    if version in vs:
        if vs[version].get("sha256") == rec.get("sha256"):
            return OpResult("add-version", name, [f"{name} {version} is already registered with the same sha256 - nothing to do"],
                            "", manifest_changed=False)
        raise OpError(f"{name} {version} already exists with a different sha256 - released versions are immutable; "
                      "publish a new version number")
    vs[version] = rec
    _sort_versions(entry)
    rings = entry.setdefault("rings", {})
    rings["dev"] = version
    entry["rings"] = {r: rings[r] for r in RINGS if r in rings}
    return OpResult("add-version", name,
                    [f"added {k} {name} {version} (sha256 {str(rec['sha256'])[:12]}...)", f"assigned to ring dev only",
                     f"promote with: python -m registry promote {name} --to pilot"],
                    f"registry: add {name} {version} to dev", f"{version} -> dev", extra={"kind": k})


# ---- promote / rollback ----------------------------------------------------------------------------
def promote(m: dict, name: str, to: str, version: str | None = None) -> OpResult:
    kind, entry = resolve(m, name)
    order = ring_order(m)
    if to not in order or to == order[0]:
        raise OpError(f"--to must be one of {order[1:]} (dev is only assigned via add-version)")
    prev = order[order.index(to) - 1]
    rings = entry.setdefault("rings", {})
    src = rings.get(prev)
    if not src:
        raise OpError(f"{name} has no version in ring {prev} yet - nothing to promote to {to}")
    v = version or src
    if v not in (entry.get("versions") or {}):
        raise OpError(f"{name} {v} is not a registered version")
    if versions.compare(v, src) > 0:
        raise OpError(f"{name} {v} is newer than what ring {prev} runs ({src}): promote through {prev} first")
    if rings.get(to) == v:
        return OpResult("promote", name, [f"{name} {v} already runs in {to} - nothing to do"], "", manifest_changed=False)
    old = rings.get(to)
    if old and versions.compare(v, old) < 0:
        raise OpError(f"{name} {v} is older than {old} already in {to}; use `rollback` for downgrades")
    rings[to] = v
    entry["rings"] = {r: rings[r] for r in RINGS if r in rings}
    lines = [f"{name}: ring {to} {old or '(none)'} -> {v}"]
    if kind == "automation" and entry.get("status") == "paused":
        lines.append(f"warning: {name} is paused ({entry.get('paused_reason')}); resume separately")
    return OpResult("promote", name, lines, f"registry: promote {name} {v} to {to}", f"{old or '-'} -> {v} in {to}")


def rollback(m: dict, name: str, ring: str, to: str) -> OpResult:
    kind, entry = resolve(m, name)
    order = ring_order(m)
    if ring not in order:
        raise OpError(f"--ring must be one of {order}")
    if to not in (entry.get("versions") or {}):
        raise OpError(f"{name} {to} is not a registered version (known: {', '.join(entry.get('versions') or {})})")
    rings = entry.setdefault("rings", {})
    changed = []
    for r in order[order.index(ring):]:
        cur = rings.get(r)
        if cur is None:
            continue
        if versions.compare(cur, to) > 0:
            rings[r] = to
            changed.append(f"{r}: {cur} -> {to}")
    if not changed:
        raise OpError(f"{name} is already at or below {to} in {ring} and later rings - nothing to roll back")
    entry["rings"] = {r: rings[r] for r in RINGS if r in rings}
    return OpResult("rollback", name, [f"{name} rolled back"] + changed + ["endpoints heal to this version on their next scheduled run"],
                    f"registry: ROLLBACK {name} to {to} ({ring}+)", "; ".join(changed))


# ---- kill-switch -----------------------------------------------------------------------------------
def pause(m: dict, name: str, reason: str) -> OpResult:
    entry = _need_automation(m, name)
    reason = clean_reason(reason, required=True)
    if entry.get("status") == "paused" and entry.get("paused_reason") == reason:
        return OpResult("pause", name, [f"{name} is already paused with that reason"], "", manifest_changed=False)
    entry["status"], entry["paused_reason"] = "paused", reason
    return OpResult("pause", name, [f"{name}: status active -> paused ({reason})",
                                    "wrapper-core halts it at the next self-heal check; no payload runs"],
                    f"registry: PAUSE {name} - {reason[:60]}", reason)


def cancel_run(m: dict, name: str, run_id: str, reason: str) -> OpResult:
    entry = _need_automation(m, name)
    reason = clean_reason(reason, required=True)
    now = utcnow()
    try:
        value = cancellation.validate({'run_id': run_id, 'requested_at': iso(now),
            'expires_at': iso(now + timedelta(hours=1)), 'reason': reason})
    except ValueError as exc:
        raise OpError(str(exc)) from exc
    entry['cancellation'] = value
    return OpResult('cancel-run', name, [f'Cancel exact run {run_id} after reviewed manifest publication',
        'Requires a connected endpoint with pinned registry keys; external effects cannot be undone'],
        f'registry: cancel run {run_id} of {name}', reason)


def resume(m: dict, name: str, reason: str) -> OpResult:
    entry = _need_automation(m, name)
    reason = clean_reason(reason, required=True)
    if entry.get("status") != "paused":
        return OpResult("resume", name, [f"{name} is not paused - nothing to do"], "", manifest_changed=False)
    entry["status"], entry["paused_reason"] = "active", ""
    return OpResult("resume", name, [f"{name}: status paused -> active"], f"registry: resume {name} - {reason[:60]}", reason)


def fleet_pause(m: dict, reason: str) -> OpResult:
    reason = clean_reason(reason, required=True)
    m["fleet"] = {"paused": True, "paused_reason": reason}
    return OpResult("fleet-pause", "fleet", [f"FLEET PAUSED: {reason}", "every automation halts at its next run"],
                    f"registry: FLEET PAUSE - {reason[:60]}", reason)


def fleet_resume(m: dict, reason: str) -> OpResult:
    reason = clean_reason(reason, required=True)
    if not (m.get("fleet") or {}).get("paused"):
        return OpResult("fleet-resume", "fleet", ["fleet is not paused - nothing to do"], "", manifest_changed=False)
    m["fleet"] = {"paused": False, "paused_reason": ""}
    return OpResult("fleet-resume", "fleet", ["fleet resumed"], f"registry: fleet resume - {reason[:60]}", reason)


# ---- decommission ----------------------------------------------------------------------------------
def decommission(m: dict, name: str, reason: str) -> OpResult:
    entry = _need_automation(m, name)
    reason = clean_reason(reason, required=True)
    if entry.get("status") != "paused":
        raise OpError(f"{name} must be paused first (so machines have stopped it) - run `pause` and let it merge")
    removed_rules = []
    for other, oe in (m.get("automations") or {}).items():
        if other == name:
            continue
        rules = (oe or {}).get("triggers") or []
        keep = [t for t in rules if t.get("on_automation") != name]
        if len(keep) != len(rules):
            removed_rules.append(other)
            if keep:
                oe["triggers"] = keep
            else:
                oe.pop("triggers", None)
    del m["automations"][name]
    lines = [f"removed {name} from the manifest", "installed copies halt as 'not registered'; users uninstall via the NSIS uninstaller"]
    if removed_rules:
        lines.append("also removed trigger rules in: " + ", ".join(removed_rules))
    return OpResult("decommission", name, lines, f"registry: DECOMMISSION {name}", reason, extra={"removed_rules_in": removed_rules})


# ---- new-automation --------------------------------------------------------------------------------
def new_automation(m: dict, name: str, *, owner: str, description: str, owner_team: str = "", systems: list[str] | None = None,
                   data_classification: str = "internal", llm_allowed: str = "internal", time: str = "09:00",
                   timezone: str = "UTC", tags: list[str] | None = None, process_owner: str = "") -> OpResult:
    if not NAME_RE.match(name):
        raise OpError("name must be lower-case letters, digits and dashes (e.g. automation-invoice-router)")
    if name in (m.get("automations") or {}) or name in (m.get("components") or {}):
        raise OpError(f"{name!r} already exists")
    if not EMAIL_RE.match(owner):
        raise OpError("--owner must be an email address (failure alerts are routed to it)")
    if data_classification not in CLASSIFICATIONS or llm_allowed not in CLASSIFICATIONS:
        raise OpError(f"classification must be one of {CLASSIFICATIONS}")
    if not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", time):
        raise OpError("--time must look like 09:00")
    systems = systems or ["none"]
    stanza = {
        "description": description,
        "owner": owner,
        "owner_team": owner_team or "TODO owner team",
        "systems": systems,
        "data_classification": data_classification,
        "status": "paused",
        "paused_reason": "awaiting first release (new automation skeleton)",
        "llm_allowed_classification": llm_allowed,
        "rings": {},
        "versions": {},
        "schedule": {
            "timezone": timezone,
            "expected_duration_ms": {"baseline": 120000, "warn_threshold": 2.0},
            "maintenance_windows": [{"days": ["Saturday", "Sunday"]}],
            "slots": [{"id": "daily", "type": "daily", "time": time, "params": {}}],
        },
        "error_handling": {"max_retries": 3, "network_retry_wait_s": 60, "backoff_multiplier": 2.0,
                           "skip_on_data_error": True, "escalate_after_retries": True},
        "notify_on_complete": False,
        "catalog": {
            "summary": description[:200],
            "systems": systems,
            "owner_team": owner_team or "TODO owner team",
            "data_classification": data_classification,
            "process_owner": process_owner or owner,
            "links": [],
            "minutes_per_item": 0,
            "tags": tags or ["new"],
        },
    }
    m.setdefault("automations", {})[name] = stanza
    return OpResult("new-automation", name,
                    [f"added skeleton for {name} (paused until its first release)",
                     "next: package + `add-version`, test in dev, then `promote` and `resume`"],
                    f"registry: new automation {name}", f"owner {owner}")


# ---- triggers.json ---------------------------------------------------------------------------------
def add_trigger(doc: dict, m: dict, automation: str, slot: str | None, params: dict | None, source: str = "operator",
                requested_by: str | None = None, prune_days: int = 30) -> OpResult:
    entry = _need_automation(m, automation)
    poll = [s for s in ((entry.get("schedule") or {}).get("slots") or []) if s.get("type") == "poll"]
    if not poll:
        raise OpError(f"{automation} has no `poll` slot, so a trigger would never be consumed. Add a poll slot to its schedule "
                      "(type: poll, every_minutes: N) via a normal MR first.")
    ids = [s["id"] for s in poll]
    slot = slot or ids[0]
    if slot not in ids:
        raise OpError(f"slot {slot!r} is not a poll slot of {automation} (poll slots: {ids})")
    if entry.get("status") == "paused":
        raise OpError(f"{automation} is paused - a trigger would be ignored. Resume it first.")
    stamp = now_iso()
    trig = {"id": f"t-{stamp.replace('-', '').replace(':', '')}-{uuid.uuid4().hex[:8]}", "automation": automation, "slot": slot,
            "params": {str(k): str(v) for k, v in (params or {}).items()}, "created_at": stamp, "source": source}
    if requested_by:
        trig["requested_by"] = requested_by
    kept = [t for t in doc.get("triggers", []) if str(t.get("created_at", "9999")) >= _days_before(stamp, prune_days)]
    kept.append(trig)
    doc["triggers"] = kept
    return OpResult("trigger-add", automation,
                    [f"queued trigger {trig['id']} for {automation} (slot {slot}, params {trig['params'] or '{}'})",
                     "machines pick it up at their next poll run after the registry is republished"],
                    f"registry: trigger {automation}", f"{trig['id']} params={trig['params']}",
                    manifest_changed=False, triggers_changed=True, extra={"trigger": trig})


def _days_before(stamp: str, days: int) -> str:
    from datetime import datetime, timedelta, timezone
    base = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (base - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def preview(m: dict, fn, *args, **kwargs) -> tuple[OpResult, str, str]:
    """Apply an op to a deep copy; return (result, before_yaml, after_yaml)."""
    from .store import dump_manifest
    work = copy.deepcopy(m)
    res = fn(work, *args, **kwargs)
    return res, dump_manifest(m), dump_manifest(work)


# ---- reviewed authoring operations ---------------------------------------------------------------
_EDIT_FIELDS = {"description", "owner", "owner_team", "catalog", "systems", "data_classification", "schedule", "platforms"}
_PIPELINE_FIELDS = {"model", "enabled", "description", "owner", "steps", "require_authenticated_runs", "output_classification"}


def _refuse(condition, message):
    if not condition:
        raise OpError(message)


def _platforms(value):
    _refuse(isinstance(value, list) and bool(value) and all(isinstance(v, str) and v in ("windows", "macos") for v in value),
            "platforms must contain windows and/or macos")
    return sorted(set(value))


def _validate_work(work):
    from .checks import validate_all
    try:
        report = validate_all(work)
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        raise OpError("invalid authoring fields: " + str(exc)) from None
    if report.errors:
        raise OpError("resulting manifest would be invalid: " + "; ".join(report.errors))


def create_automation(m, target, params, reason):
    clean_reason(reason, required=True)
    _refuse(isinstance(params.get("owner"), str), "owner must be an email address")
    _refuse(isinstance(params.get("description"), str) and 1 <= len(params["description"]) <= 2000, "description must have 1–2000 characters")
    _refuse(isinstance(params.get("owner_team", ""), str), "owner_team must be text")
    work = copy.deepcopy(m)
    result = new_automation(work, target, owner=params["owner"], description=params["description"],
        owner_team=params.get("owner_team", ""), data_classification=params.get("classification", "internal"))
    work["automations"][target]["platforms"] = _platforms(params.get("platforms", ["windows"]))
    _validate_work(work)
    m.clear(); m.update(work)
    return result


def edit_automation(m, target, params, reason):
    reason = clean_reason(reason, required=True)
    _refuse(bool(params), "edit-automation needs at least one field")
    if "schedule" in params:
        from wrapper_core import manifest as runtime_manifest
        schedule = params["schedule"]
        _refuse(isinstance(schedule, dict), "schedule must be an object")
        zone = schedule.get("timezone")
        _refuse(isinstance(zone, str) and bool(zone), "schedule requires an explicit timezone")
        try:
            runtime_manifest._tz(zone, strict=True)
        except ValueError as exc:
            raise OpError(str(exc)) from None
    work = copy.deepcopy(m)
    entry = _need_automation(work, target)
    for key, value in params.items():
        if key == "platforms":
            value = _platforms(value)
        entry[key] = copy.deepcopy(value)
    if "data_classification" in params:
        entry.setdefault("catalog", {})["data_classification"] = params["data_classification"]
    _validate_work(work)
    m.clear(); m.update(work)
    return OpResult("edit-automation", target, ["updated " + ", ".join(sorted(params))],
                    f"registry: edit automation {target}", reason)


def validate_pipeline(m, target, definition):
    _refuse(isinstance(target, str) and NAME_RE.fullmatch(target), "invalid pipeline name")
    _refuse(isinstance(definition, dict) and not (set(definition) - _PIPELINE_FIELDS), "unknown pipeline fields")
    _refuse(definition.get("model", "event-chain") == "event-chain", "only event-chain pipelines are supported")
    _refuse(type(definition.get("enabled", False)) is bool, "pipeline enabled must be a boolean")
    _refuse(isinstance(definition.get("description"), str) and 1 <= len(definition["description"]) <= 500, "pipeline description must have 1–500 characters")
    _refuse(isinstance(definition.get("owner"), str) and EMAIL_RE.fullmatch(definition["owner"]), "pipeline owner must be an email address")
    _refuse(type(definition.get('require_authenticated_runs', False)) is bool, 'require_authenticated_runs must be boolean')
    _refuse(definition.get('output_classification', 'internal') in ('internal', 'public'), 'invalid output_classification')
    steps = definition.get("steps")
    _refuse(isinstance(steps, list) and 2 <= len(steps) <= 4, "event-chain pipelines need 2–4 steps")
    normalized, names, rings = [], set(), set()
    for index, step in enumerate(steps):
        _refuse(isinstance(step, dict) and not (set(step) - {"automation", "ring", "slot", "params", "on_status", "when", "map_params", "approval_required"}), "unknown pipeline step fields")
        name = step.get("automation")
        _refuse(isinstance(name, str) and NAME_RE.fullmatch(name), "invalid automation reference")
        _refuse(name not in names, "pipeline loops/repeated automations are not supported")
        names.add(name)
        entry = _need_automation(m, name)
        ring = step.get("ring", "dev")
        _refuse(isinstance(ring, str) and ring in RINGS, "invalid pipeline ring")
        _refuse((entry.get("rings") or {}).get(ring) in (entry.get("versions") or {}), "pipeline automation is not released in its ring")
        rings.add(ring)
        slot = step.get("slot")
        polls = {s.get("id") for s in ((entry.get("schedule") or {}).get("slots") or []) if isinstance(s, dict) and s.get("type") == "poll"}
        _refuse(isinstance(slot, str) and slot in polls, "every pipeline step needs an existing poll slot")
        status = step.get("on_status", "success")
        _refuse(isinstance(status, str) and status in ("success", "failed", "partial", "any"), "invalid pipeline on_status")
        params = step.get("params", {})
        _refuse(isinstance(params, dict) and len(params) <= 20, "pipeline params must have at most 20 scalar entries")
        _refuse(all(isinstance(k, str) and len(k) <= 64 and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", k) and
                    (v is None or type(v) in (str, int, float, bool)) and (not isinstance(v, float) or math.isfinite(v)) and
                    len(str(v)) <= 200 for k, v in params.items()), "pipeline params must have safe names and bounded finite scalar values")
        from wrapper_core.pipelines import validate_options
        try:
            options = validate_options(definition, step, index)
        except ValueError as exc:
            raise OpError(str(exc)) from exc
        normalized.append({"automation": name, "ring": ring, "slot": slot, "params": copy.deepcopy(params), "on_status": status, **copy.deepcopy(options)})
    _refuse(len(rings) == 1, "pipeline steps must use the same ring")
    return {"model": "event-chain", "enabled": definition.get("enabled", False), "description": definition["description"],
            "owner": definition["owner"], "steps": normalized, **{k: definition[k] for k in ("require_authenticated_runs", "output_classification") if k in definition}}


def save_pipeline(m, target, params, reason):
    reason = clean_reason(reason, required=True)
    normalized = validate_pipeline(m, target, params)
    work = copy.deepcopy(m)
    work.setdefault("pipelines", {})[target] = normalized
    _validate_work(work)
    m.clear(); m.update(work)
    return OpResult("upsert-pipeline", target, ["saved reviewed event-chain definition (polling, maximum four unique automations)"],
                    f"registry: save pipeline {target}", reason)


def delete_pipeline(m, target, reason):
    reason = clean_reason(reason, required=True)
    _refuse(target in (m.get("pipelines") or {}), "pipeline not found")
    del m["pipelines"][target]
    return OpResult("delete-pipeline", target, ["removed pipeline definition; queued lineage will no longer advance"],
                    f"registry: delete pipeline {target}", reason)


def run_pipeline(m, target, reason, params, doc, actor):
    reason = clean_reason(reason, required=True)
    definition = validate_pipeline(m, target, (m.get("pipelines") or {}).get(target))
    _refuse(definition["enabled"], "pipeline is disabled; enable it through a reviewed registry change")
    _refuse(not params, "pipeline-run does not accept parameter overrides; edit the reviewed definition")
    _refuse(len(doc.get("pipeline_runs") or {}) < 500, "pipeline checkpoint capacity reached; archive/prune old runs before starting more")
    first = definition["steps"][0]
    _refuse(not (m.get("fleet") or {}).get("paused"), "fleet is paused")
    result = add_trigger(doc, m, first["automation"], first["slot"], first["params"],
                         source="pipeline-operator", requested_by=actor)
    result.extra["trigger"].update({"pipeline": target, "pipeline_run": uuid.uuid4().hex, "pipeline_step": 0,
                                    "ring": first["ring"], "depth": 0,
                                    "pipeline_digest": wc_manifest.pipeline_digest(m, target)})
    run_id = result.extra['trigger']['pipeline_run']
    doc.setdefault('pipeline_runs', {})[run_id] = {
        'pipeline': target, 'digest': result.extra['trigger']['pipeline_digest'], 'status': 'running', 'step': 0,
        'created_at': result.extra['trigger']['created_at'], 'updated_at': result.extra['trigger']['created_at'],
        'steps': {'0': {'status': 'queued', 'trigger_id': result.extra['trigger']['id']}}}
    result.action, result.target = "pipeline-run", target
    result.mr_title = f"registry: run pipeline {target}"
    result.detail = reason
    return result


def decide_pipeline(m, target, params, reason, doc, principal, decision):
    from wrapper_core.pipelines import decision_for
    reason = clean_reason(reason, required=True)
    _refuse(isinstance(principal, str) and re.fullmatch(r'(github|gitlab):[A-Za-z0-9][A-Za-z0-9_.@-]{0,100}', principal),
            'pipeline decisions require trusted provider CI identity')
    definition = validate_pipeline(m, target, (m.get('pipelines') or {}).get(target))
    run_id, step, digest = params.get('pipeline_run'), params.get('step'), params.get('digest')
    _refuse(isinstance(run_id, str) and re.fullmatch(r'[0-9a-f]{32}', run_id) and type(step) is int and 1 <= step < len(definition['steps']), 'invalid exact pipeline run/step')
    _refuse(isinstance(digest, str) and digest == wc_manifest.pipeline_digest(m, target), 'pipeline definition/releases changed; start a new run')
    state = (doc or {}).get('pipeline_runs', {}).get(run_id)
    _refuse(isinstance(state, dict) and state.get('pipeline') == target and state.get('digest') == digest
            and state.get('status') == 'waiting_approval' and state.get('next_step') == step,
            'exact waiting approval gate not found in protected checkpoint')
    _refuse(definition['steps'][step].get('approval_required') is True, 'step has no approval gate')
    _refuse(not decision_for(m, target, run_id, step, digest), 'approval gate already decided')
    _refuse(len(m.get('pipeline_decisions') or {}) < 500, 'pipeline decision retention limit reached; archive old reviewed decisions')
    m.setdefault('pipeline_decisions', {})[f'{run_id}:{step}'] = {
        'pipeline': target, 'pipeline_run': run_id, 'step': step, 'digest': digest, 'decision': decision,
        'actor': principal, 'reason': reason, 'decided_at': now_iso()}
    return OpResult('pipeline-' + decision, target, [f'{decision} exact pipeline run {run_id} step {step}; effective after reviewed merge'],
                    f'registry: {decision} pipeline {target}', reason)


# ---- dispatcher shared by the CLI `ops-action` command, the CI job and the admin panel precompute -------------
ACTION_PARAMS = {
    "pause": set(), "resume": set(), "fleet-pause": set(), "fleet-resume": set(), "decommission": set(),
    "new-automation": {"owner", "description", "owner_team", "classification", "platforms"},
    "edit-automation": _EDIT_FIELDS,
    "upsert-pipeline": _PIPELINE_FIELDS, "delete-pipeline": set(), "pipeline-run": set(),
    "device-enroll": {"public_key", "host", "automations", "rings"}, "device-revoke": set(),
    "cancel-run": {"run_id"},
    "pipeline-approve": {"pipeline_run", "step", "digest"}, "pipeline-reject": {"pipeline_run", "step", "digest"},
    "promote": {"to", "version"}, "rollback": {"ring", "to"}, "trigger-add": {"slot", "params"},
}
MANIFEST_ACTIONS = {"device-enroll", "device-revoke","pipeline-approve", "pipeline-reject", "cancel-run", "new-automation", "edit-automation", "upsert-pipeline", "delete-pipeline", "pause", "resume", "fleet-pause", "fleet-resume", "decommission", "promote", "rollback"}


def apply_action(m: dict, action: str, target: str, reason: str = "", params: dict | None = None,
                 triggers_doc: dict | None = None, actor: str | None = None, approval_principal: str | None = None) -> OpResult:
    params = params or {}
    if action not in ACTION_PARAMS:
        raise OpError(f"unknown action {action!r}; allowed: {', '.join(sorted(ACTION_PARAMS))}")
    extra = set(params) - ACTION_PARAMS[action]
    if extra:
        raise OpError(f"{action} does not accept parameter(s): {', '.join(sorted(extra))}")
    if action in ("fleet-pause", "fleet-resume"):
        return (fleet_pause if action == "fleet-pause" else fleet_resume)(m, reason)
    if not NAME_RE.match(target or ""):
        raise OpError(f"invalid target {target!r}")
    if action in ('device-enroll', 'device-revoke'):
        from .device_policy import apply
        return apply(m, action, target, reason, params)
    if action == "new-automation":
        return create_automation(m, target, params, reason)
    if action == "edit-automation":
        return edit_automation(m, target, params, reason)
    if action == "upsert-pipeline":
        return save_pipeline(m, target, params, reason)
    if action == "delete-pipeline":
        return delete_pipeline(m, target, reason)
    if action in ('pipeline-approve', 'pipeline-reject'):
        return decide_pipeline(m, target, params, reason, triggers_doc, approval_principal, action[len('pipeline-'):])
    if action == "pipeline-run":
        if triggers_doc is None:
            raise OpError("pipeline-run requires the protected trigger document")
        return run_pipeline(m, target, reason, params, triggers_doc, actor)
    if action == "cancel-run":
        return cancel_run(m, target, params.get("run_id"), reason)
    if action == "pause":
        return pause(m, target, reason)
    if action == "resume":
        return resume(m, target, reason)
    if action == "decommission":
        return decommission(m, target, reason)
    if action == "promote":
        if "to" not in params:
            raise OpError("promote needs PARAMS {\"to\": \"pilot|broad\"}")
        return promote(m, target, str(params["to"]), params.get("version"))
    if action == "rollback":
        if not {"ring", "to"} <= set(params):
            raise OpError("rollback needs PARAMS {\"ring\": ..., \"to\": version}")
        clean_reason(reason, required=True)
        return rollback(m, target, str(params["ring"]), str(params["to"]))
    if action == "trigger-add":
        p = params.get("params") or {}
        if not isinstance(p, dict):
            raise OpError("trigger-add PARAMS.params must be an object")
        return add_trigger(triggers_doc if triggers_doc is not None else {"triggers": []}, m, target, params.get("slot"), p,
                           source="admin-panel", requested_by=actor)
    raise OpError(f"unhandled action {action}")  # pragma: no cover
