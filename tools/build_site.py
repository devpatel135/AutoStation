#!/usr/bin/env python3
"""Build the whole AutoStation site (GitHub Pages): landing, install center, docs, registry portal, dashboards, program, operator console.

    python tools/build_site.py --out site --demo                       # everything, with synthetic fleet data (clearly labelled)
    python tools/build_site.py --out site --registry registry-out      # real registry (from tools/build_registry.py) + no fleet data yet
    python tools/build_site.py --out site --live-data ingest-out       # real fleet data: DIR/archive (+ DIR/manifest.yaml)
    python tools/build_site.py --out site --demo-data e2e-out          # any archive, labelled DEMO DATA (e.g. tools/e2e_demo.py output)

Layout of ``site/``::

    index.html  install/ (index, <automation>.html, catalog.json, bootstrap.ps1)  docs/ (*.html, search-index.json, assessment.html)
    portal/ (registry catalog + admin panel)  dashboard/  program/  jobs/ machines/ queues/ schedules/ audit/  registry/ (manifest.yaml, artifacts/...)  status.json

Everything is static. Nothing is fetched at build time unless ``--fetch-installer-sha`` is given (reads the ``.sha256`` release assets so
install pages can show the installer hash).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "site"))

import site_common as sc  # noqa: E402
from site_common import ROOT, SiteConfig, esc, now_iso, write  # noqa: E402
import publication
import site_app, site_docs, site_install, site_landing, site_obs, site_ops  # noqa: E402

from registry import store as reg_store  # noqa: E402
from registry.portal import build as portal_build  # noqa: E402
from wrapper_core import miniyaml  # noqa: E402

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

DEMO_PROGRAM_YAML = """currency: USD
hourly_cost: 55
uipath: {license_cost_per_robot_per_year: 12000, robots_retired: 4, orchestrator_cost_per_year: 30000}
llm_cost_per_1k_calls: 0
"""


def sha256_of(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build_dashboards(out: Path, archive: Path, manifest: Path | None, cfg: SiteConfig, program_cfg: Path | None, now=None, existing_triggers=None) -> dict:
    """Run the logging pipeline into a temp dir, publish dashboard/ and program/ separately."""
    from automation_logging import pipeline
    old_env = {k: os.environ.get(k) for k in ("AUTOMAGIX_HOME", "AUTOSTATION_LLM_ENDPOINT")}
    with tempfile.TemporaryDirectory(prefix="amx-site-") as tmp:
        os.environ["AUTOMAGIX_HOME"] = str(Path(tmp) / "home")
        if cfg.demo and not os.environ.get("AUTOSTATION_LLM_ENDPOINT"):
            os.environ["AUTOSTATION_LLM_ENDPOINT"] = "mock://"   # demo diagnoses come from the offline mock model
        try:
            tmp_out = Path(tmp) / "pub"
            if existing_triggers and Path(existing_triggers).is_file():
                tmp_out.mkdir(parents=True, exist_ok=True)
                shutil.copy2(existing_triggers, tmp_out / "triggers.json")
            summary = pipeline.build(archive, manifest, Path(tmp) / "state", tmp_out, now, program_config=program_cfg,
                                     max_llm_calls=5 if cfg.demo else 0)
        finally:
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        if (out / "dashboard").exists():
            shutil.rmtree(out / "dashboard")
        if (out / "program").exists():
            shutil.rmtree(out / "program")
        prog = tmp_out / "program"
        if prog.is_dir():
            shutil.copytree(prog, out / "program")
            shutil.rmtree(prog)
        shutil.copytree(tmp_out, out / "dashboard")
    return {"errors": summary.get("errors", []), "stages": {k: v for k, v in summary.get("stages", {}).items() if k != "alert"}}


def build(out: Path, repo: Path = ROOT, *, registry: Path | None = None, manifest: Path | None = None, demo: bool = False,
          demo_data: Path | None = None, live_data: Path | None = None, github_repo: str | None = None, fetch_installer_sha: bool = False,
          installer_sha_file: Path | None = None, program_config: Path | None = None, installer_url_template: str | None = None, now=None, local_preview: bool = False,
          publication_policy: Path | None = None, pipeline_state_out: Path | None = None) -> dict:
    out, repo = Path(out), Path(repo)
    local_preview = publication.permit_preview(local_preview)
    publish_policy = publication.load(publication_policy or repo / "components/automation-registry/publication.policy.json")
    if pipeline_state_out and (out.resolve() == Path(pipeline_state_out).resolve() or out.resolve() in Path(pipeline_state_out).resolve().parents):
        raise ValueError("Private pipeline state must stay outside the published site")
    if out.exists() and any(out.iterdir()) and not any((out / m).exists() for m in ("status.json", ".nojekyll")):
        raise SystemExit(f"error: --out {out} is not empty and does not look like a site build; refusing to wipe it")
    if out.exists():  # clear the contents, not the directory itself (a dev server or a Windows shell may be sitting in it)
        for child in out.iterdir():
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    out.mkdir(parents=True, exist_ok=True)

    repo_name = github_repo or os.environ.get("GITHUB_REPOSITORY") or sc.DEFAULT_REPO
    if not REPO_RE.match(repo_name):   # the repo ends up in links and in copy-paste commands (gh attestation verify ...)
        raise SystemExit(f"error: {repo_name!r} is not a valid owner/repo")
    cfg = SiteConfig(repo=repo_name, built_at=now_iso(), commit=sc.git_commit())
    portal_cfg_file = repo / "components" / "automation-registry" / "portal.config.json"
    portal_cfg = sc.read_json(portal_cfg_file, {}) or {}
    cfg.installer_url_template = installer_url_template or portal_cfg.get("installer_url_template") or sc.DEFAULT_INSTALLER_TEMPLATE
    if not str(cfg.installer_url_template).startswith("https://"):
        raise SystemExit("error: installer_url_template must be an https:// URL (the install pages tell people to run what it downloads)")
    tmp_root = Path(tempfile.mkdtemp(prefix="amx-site-build-"))

    # ---- data sources -----------------------------------------------------------------------------------
    data_dir = None
    if demo:
        from automation_logging import sample
        data_dir = tmp_root / "demo"
        sample.write(data_dir, now, 7, 14)
        cfg.demo = True
    elif demo_data:
        data_dir, cfg.demo = Path(demo_data), True
    elif live_data:
        data_dir = Path(live_data)
    archive = (data_dir / "archive") if data_dir and (data_dir / "archive").is_dir() else None
    data_manifest = None
    if data_dir:
        for cand in (data_dir / "manifest.yaml", data_dir / "registry" / "manifest.yaml"):
            if cand.is_file():
                data_manifest = cand
                break

    # ---- registry manifest for catalog/install pages ------------------------------------------------------
    if registry:
        manifest_path = Path(registry) / "manifest.yaml"
    else:
        manifest_path = Path(manifest) if manifest else repo / "components" / "automation-registry" / "manifest.yaml"
        cfg.notes.append("no --registry given: install pages use the source manifest (hashes may be placeholders; run tools/build_registry.py)")
    m = reg_store.load_manifest(manifest_path)
    display_archive = archive if (cfg.demo or local_preview) else None
    publish_summary = {'schema_version':1,'telemetry':'local-private' if local_preview else 'none'}
    private_dashboard = None
    if archive and not cfg.demo and not local_preview:
        private_dashboard = tmp_root / 'private-computation'
        build_dashboards(private_dashboard, archive, data_manifest or manifest_path, cfg, None, now,
                         existing_triggers=manifest_path.parent / 'triggers.json')
        if publish_policy['telemetry'] == 'aggregate':
            publish_summary = publication.aggregate(archive,m,publish_policy,now)
    elif archive and local_preview:
        (out / '.autostation-local-preview').write_text('Never publish this local private preview.\n')
    if registry:
        control_path = Path(registry) / 'triggers.json'
        if control_path.is_file():
            publication.validate_control(m,json.loads(control_path.read_text()))

    sc.write_assets(out)
    pages: list[str] = ["index.html"]

    # ---- dashboards first (the portal wants their signals/runs) --------------------------------------------
    program_cfg = Path(program_config) if program_config else None
    if cfg.demo and not program_cfg:
        program_cfg = tmp_root / "program.yaml"
        program_cfg.write_text(DEMO_PROGRAM_YAML, encoding="utf-8")
    elif not program_cfg:
        cand = repo / "components" / "automation-logging" / "program.yaml"
        program_cfg = cand if cand.is_file() else None
    dash_info: dict = {}
    if display_archive:
        dash_info = build_dashboards(out, display_archive, data_manifest or manifest_path, cfg, program_cfg, now,
                                     existing_triggers=manifest_path.parent / "triggers.json")
        pages += ["dashboard/index.html", "program/index.html"]
        for e in dash_info.get("errors", []):
            cfg.notes.append(f"dashboard stage {e.get('stage')}: {e.get('error')}")
    else:
        msg = ("<p><strong>Waiting for the first run.</strong> Nothing is charted yet because no installed automation has reported. "
               "Installed automations push every run's log, heartbeat and failure evidence to the private logs repository; this site ingests it "
               "every 30 minutes and after every release.</p><ol><li>Install the automation from the <a href=\"../install/index.html\">install center</a> "
               "(use the connected installer) and let it run once.</li>"
               "<li>One-time setup if you have not done it: <a href=\"../docs/LIVE_LOGGING.html\">Live logging setup</a> (create the private logs repo and add the "
               "<code>LOGGING_TOKEN</code> secret).</li></ol>")
        for rel, title, active in (("dashboard/index.html", "Fleet dashboard", "dashboard"), ("program/index.html", "Program dashboard", "program")):
            pages.append(site_landing.build_placeholder(out, cfg, rel, title, active, msg))

    # ---- registry portal --------------------------------------------------------------------------------------
    pcfg = dict(portal_cfg)
    pcfg.update({"home_url": "../index.html", "github_repo": cfg.repo, "platform": "github", "installer_url_template": cfg.installer_url_template,
                 "install_page_template": "../install/{name}.html"})
    pcfg_file = tmp_root / "portal.config.json"
    pcfg_file.write_text(json.dumps(pcfg), encoding="utf-8")
    sig = out / "dashboard" / "signals.json"
    runs = out / "dashboard" / "runs-latest.json"
    gov = repo / "docs" / "GOVERNANCE.md"
    portal_build.build_portal(manifest_path, out / "portal", signals=str(sig) if sig.is_file() else None,
                              runs=str(runs) if runs.is_file() else None, config_path=pcfg_file,
                              governance=str(gov) if gov.is_file() else None)
    pages += ["portal/index.html", "portal/admin.html"]

    # ---- registry files for self-heal (endpoints read <pages>/registry/manifest.yaml) -----------------------
    if registry:
        shutil.copytree(registry, out / "registry")
        for junk in ("build-summary.json",):
            (out / "registry" / junk).unlink(missing_ok=True)
        pages.append("registry/manifest.yaml")

    # ---- install center -----------------------------------------------------------------------------------------
    shas: dict[str, str | None] = {}
    given = sc.read_json(Path(installer_sha_file), {}) if installer_sha_file else {}
    for name in (m.get("automations") or {}):
        s = site_install._sha_or_none(given.get(name))   # only a real 64-hex digest is ever embedded in a page or command
        if not s and fetch_installer_sha and site_install.SAFE_NAME.match(str(name)):
            s = site_install.fetch_installer_sha(cfg.installer_url(name))
        shas[name] = s
    runtimes = {}
    for name in (m.get("automations") or {}):
        d = repo / "components" / "automations" / name / "automation.yaml"
        if d.is_file():
            runtimes[name] = (miniyaml.loads(d.read_text(encoding="utf-8")) or {}).get("runtime")
    rb = repo / "docs" / "RUNBOOKS.md"
    inst = site_install.build_install_center(out, m, cfg, runbooks_md=rb.read_text(encoding="utf-8") if rb.is_file() else "", runtimes=runtimes, shas=shas)
    pages += inst["pages"] + ["install/catalog.json", "install/bootstrap.ps1"]

    # ---- docs -----------------------------------------------------------------------------------------------------
    docs_info = site_docs.build_docs_site(out, repo, cfg)
    pages += docs_info["pages"]

    # ---- operator console (jobs, machines, queues, schedules, audit) --------------------------------------------
    ops_data = None
    if display_archive:
        from datetime import datetime, timezone
        from automation_logging import analytics
        ops_data = analytics.load_archive(display_archive, now or datetime.now(timezone.utc))
    pages += site_ops.build_ops(out, cfg, m, ops_data, repo, (out / "registry") if registry else None, now)
    pages += site_obs.build_obs(out, cfg, m, ops_data, now)
    if not cfg.demo:
        for relative in ('fleet-status.json','metrics.json'):
            target = out / relative
            values = json.loads(target.read_text())
            values['publication'] = publish_summary
            write(out,relative,json.dumps(values,sort_keys=True)+'\n')

    # ---- landing + 404 + status -------------------------------------------------------------------------------
    have = {}
    if (out / "registry" / "manifest.yaml").is_file():
        have["registry"] = True
    site_landing.build_landing(out, m, cfg, set(docs_info["docs"]), have)
    # ---- single-page app: every page above becomes a view of ONE shell with ONE tab bar; old URLs become redirect stubs ---------
    app = site_app.assemble(out, cfg, m, docs_info)
    if not cfg.demo:
        fleet_path = out / 'views/fleet.json'
        fleet_views = json.loads(fleet_path.read_text())
        fleet_views[''] = publication.note(publish_summary,local_preview) + fleet_views['']
        write(out,'views/fleet.json',json.dumps(fleet_views))
        write(out,'publication.json',json.dumps(publish_summary,sort_keys=True)+'\n')
    if pipeline_state_out:
        source = (private_dashboard or out) / 'dashboard/triggers.json'
        if source.is_file():
            state = json.loads(source.read_text())
            publication.validate_control(m,state)
            destination = Path(pipeline_state_out)
            destination.parent.mkdir(parents=True,exist_ok=True)
            destination.write_text(json.dumps(state,sort_keys=True)+'\n')
            destination.chmod(0o600)
    pages = ["index.html", "404.html", "docs/assessment.html"] + [f"views/{t}.json" for t in site_app.TAB_NAMES + list(site_app.LAZY_VIEWS)] + app["stubs"] + [
        p for p in pages if p.startswith("registry/") or p.endswith((".json", ".ps1"))]
    status = {"schema_version": 1, "built_at": cfg.built_at, "build_warnings": list(sc.BUILD_WARNINGS), "commit": cfg.commit, "repo": cfg.repo, "pages_url": cfg.pages_url,
              "mode": "demo" if cfg.demo else ("live" if archive else "no-fleet-data"),
              "publication": publish_summary,
              "registry": {"manifest_sha256": sha256_of(manifest_path), "automations": len(m.get("automations") or {}),
                           "components": sorted((m.get("components") or {}))},
              "installers": {n: {"url": cfg.installer_url(n), "sha256": s} for n, s in shas.items()},
              "docs": docs_info["docs"], "pages": sorted(set(pages)), "notes": cfg.notes, "dashboard": dash_info.get("stages", {})}
    write(out, "status.json", json.dumps(status, indent=2, sort_keys=True) + "\n")
    shutil.rmtree(tmp_root, ignore_errors=True)
    return status


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="site")
    ap.add_argument("--repo", default=str(ROOT), help="repository root (default: this checkout)")
    ap.add_argument("--registry", default=None, help="registry dir produced by tools/build_registry.py (also published under /registry/)")
    ap.add_argument("--manifest", default=None, help="manifest to use when no --registry is given")
    ap.add_argument("--demo", action="store_true", help="generate synthetic fleet data and label every dashboard DEMO DATA")
    ap.add_argument("--demo-data", default=None, help="directory with archive/ (+ manifest.yaml); labelled DEMO DATA")
    ap.add_argument("--live-data", default=None, help="directory with archive/ (+ manifest.yaml); real fleet data")
    ap.add_argument("--github-repo", default=None, help="owner/name (default $GITHUB_REPOSITORY or devpatel135/AutoStation)")
    ap.add_argument("--fetch-installer-sha", action="store_true", default=os.environ.get("AUTOSTATION_FETCH_SHA") == "1",
                    help="read <automation>-setup.exe.sha256 from the installers-latest release at build time")
    ap.add_argument("--installer-sha-file", default=None, help="JSON {automation: sha256} instead of fetching")
    ap.add_argument("--local-preview", action="store_true", help="Detailed local private preview; forbidden in publishing CI")
    ap.add_argument("--publication-policy", type=Path)
    ap.add_argument("--pipeline-state-out", type=Path)
    ap.add_argument("--program-config", default=None)
    a = ap.parse_args(argv)
    st = build(Path(a.out), Path(a.repo), registry=Path(a.registry) if a.registry else None, manifest=Path(a.manifest) if a.manifest else None,
               demo=a.demo, demo_data=Path(a.demo_data) if a.demo_data else None, live_data=Path(a.live_data) if a.live_data else None,
               github_repo=a.github_repo, fetch_installer_sha=a.fetch_installer_sha,
               installer_sha_file=Path(a.installer_sha_file) if a.installer_sha_file else None,
               program_config=Path(a.program_config) if a.program_config else None,
               local_preview=a.local_preview,publication_policy=a.publication_policy,pipeline_state_out=a.pipeline_state_out,
               )
    print(f"site built in {a.out}: {len(st['pages'])} page(s), mode {st['mode']}, {st['registry']['automations']} automation(s)")
    for n in st["notes"]:
        print("note:", n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
