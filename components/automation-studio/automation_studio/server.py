"""AUTOSTATION Studio — FastAPI server.

Hosts the design chain over HTTP + WebSocket so the wizard UI can drive
steps one at a time and stream LLM progress to the browser.

Launch via amx:
    python tools/amx.py studio [--port 8765] [--project <dir>]

Or directly:
    python -m automation_studio.server [--port 8765] [--project <dir>]

WebSocket protocol (per-step, one message per direction):
    Client → opens  ws://.../ws/{session_id}/{step_name}
    Server → sends  {"type": "start",  "step": "<name>"}
    Server → sends  {"type": "result", "step": "<name>", "data": {...}}
                 or {"type": "error",  "step": "<name>", "message": "..."}
    Connection closes after result or error.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

try:
    from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
    from fastapi.responses import FileResponse, JSONResponse
    from fastapi.staticfiles import StaticFiles
    import uvicorn
except ImportError:
    sys.exit(
        "automation-studio server requires optional deps.\n"
        "Install: pip install 'automation-studio[server]'\n"
        "or:      pip install fastapi uvicorn"
    )

from .sessions import SessionStore
from .chain import DesignSession, StepError, StepName, run_step
from .context import StudioContext, build_studio_context
from .scaffold import ScaffoldResult, scaffold_from_contract

# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(title="AUTOSTATION Studio", version="0.1.0")

# This remains a loopback-only single-user developer tool; shared governance stays in the GitHub registry and reviewed workflows.
_sessions = SessionStore(Path(os.environ.get("AUTOSTATION_STUDIO_DB", str(Path.home() / ".autostation" / "studio.db"))))
_project: Path | None = Path(os.environ["AUTOSTATION_STUDIO_PROJECT"]).resolve() if os.environ.get("AUTOSTATION_STUDIO_PROJECT") else None
_ctx_cache: StudioContext | None = None
_ctx_lock = threading.Lock()


def _get_ctx(project: Path | None = None) -> StudioContext:
    global _ctx_cache
    with _ctx_lock:
        if _ctx_cache is None:
            _ctx_cache = build_studio_context()
            selected = project or _project
            if selected:
                for filename in ("automation.yaml", "project.yaml", "README.md"):
                    source = selected / filename
                    if source.is_file() and not source.is_symlink():
                        _ctx_cache.text += "\n\n[project " + filename + "]\n" + source.read_text(encoding="utf-8")[:8000]
    return _ctx_cache


def _local_host(value: str) -> bool:
    try:
        host = urlsplit('http://' + value).hostname
        return host in {'127.0.0.1', 'localhost', '::1'}
    except ValueError:
        return False


@app.middleware('http')
async def local_boundary(request, call_next):
    # Local generation writes executable files. Defend against cross-origin requests
    # and DNS rebinding without introducing another identity/permission system.
    if not _local_host(request.headers.get('host', '')):
        return JSONResponse({'detail': 'Local authoring accepts only loopback hosts'}, status_code=403)
    origin = request.headers.get('origin')
    if origin and origin != str(request.base_url).rstrip('/'):
        return JSONResponse({'detail': 'Cross-origin local authoring is denied'}, status_code=403)
    if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
        if request.headers.get('x-autostation-local') != '1':
            return JSONResponse({'detail': 'Use the local AutoStation authoring interface'}, status_code=403)
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > 1000000:
                return JSONResponse({'detail': 'Request exceeds 1 MB'}, status_code=413)
            chunks.append(chunk)
        request._body = b''.join(chunks)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Cache-Control'] = 'no-store'
    return response


def _base_folder(raw):
    if not isinstance(raw, str) or len(raw) > 300:
        raise HTTPException(status_code=422, detail='out_dir must be a relative folder name')
    parts = raw.replace('\\', '/').split('/') if raw else ['autostation-projects']
    if raw.startswith(('/', '\\')) or any(p == '..' or ':' in p for p in parts):
        raise HTTPException(status_code=400, detail='out_dir must stay beneath your home directory')
    home = Path.home().resolve()
    base = home.joinpath(*[p for p in parts if p not in ('', '.')]).resolve()
    if base != home and home not in base.parents:
        raise HTTPException(status_code=400, detail='out_dir escapes the home directory')
    return base


# ── REST endpoints ────────────────────────────────────────────────────────────

@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "version": "0.1.0", "local_authoring": True}


@app.post("/api/sessions")
async def create_session(body: dict[str, Any]) -> dict[str, str]:
    goal = body.get("goal", "")
    if not isinstance(goal, str) or len(goal) > 12000:
        raise HTTPException(status_code=422, detail="goal must be text up to 12000 characters")
    goal = goal.strip()
    if not goal:
        raise HTTPException(status_code=422, detail="goal is required")
    ctx = _get_ctx()
    session = DesignSession.start(goal, ctx)
    _sessions[session.session_id] = session
    return {"session_id": session.session_id}


@app.post('/api/projects')
async def create_template_project(body: dict[str, Any]):
    project = body.get('project_yaml')
    if not isinstance(project, dict):
        raise HTTPException(status_code=422, detail='project_yaml must be an object')
    base = _base_folder(body.get('out_dir', ''))
    no_verify = body.get('no_verify', False)
    if type(no_verify) is not bool:
        raise HTTPException(status_code=422, detail='no_verify must be a boolean')
    result = await asyncio.to_thread(scaffold_from_contract, project, base, no_verify=no_verify)
    if result.success and result.out_path.is_dir():
        from .local_projects import register
        register(result.out_path)
    return {'success': result.success, 'out_path': str(result.out_path), 'output': result.output, 'error': result.error}


@app.get("/api/sessions/{session_id}")
async def get_session(session_id: str) -> dict[str, Any]:
    s = _sessions.get(session_id)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    return {
        "session_id": s.session_id,
        "goal": s.goal,
        "completed_steps": [st.value for st in s.completed_steps()],
        "is_design_complete": s.is_design_complete(),
        "clarifications": s.clarifications,
        "steps": s.steps,
    }


@app.post("/api/sessions/{session_id}/clarify")
async def add_clarification(session_id: str, body: dict[str, Any]) -> dict[str, bool]:
    s = _sessions.get(session_id)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    text = body.get("text", "")
    if not isinstance(text, str) or len(text) > 12000:
        raise HTTPException(status_code=422, detail="clarification must be text up to 12000 characters")
    text = text.strip()
    if text:
        s.add_clarification(text)
        _sessions[session_id] = s
    return {"ok": True}


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str) -> dict[str, bool]:
    _sessions.pop(session_id, None)
    return {"ok": True}


@app.post("/api/sessions/{session_id}/scaffold")
async def scaffold_session(session_id: str, body: dict[str, Any]) -> dict[str, Any]:
    s = _sessions.get(session_id)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")

    contract = s.result(StepName.CONTRACT)
    if contract is None:
        raise HTTPException(status_code=422, detail="contract step has not been completed")

    project_yaml = contract.get("project_yaml")
    if not project_yaml:
        raise HTTPException(status_code=422, detail="contract has no project_yaml")

    out_base = _base_folder(body.get('out_dir', ''))
    no_verify = body.get('no_verify', False)
    if type(no_verify) is not bool:
        raise HTTPException(status_code=422, detail='no_verify must be a boolean')

    result: ScaffoldResult = await asyncio.to_thread(
        scaffold_from_contract, project_yaml, out_base, no_verify=no_verify,
        automation_yaml_additions=contract.get("automation_yaml_additions")
    )
    if result.success and result.out_path.is_dir():
        from .local_projects import register
        register(result.out_path)
    return {
        "success": result.success,
        "out_path": str(result.out_path),
        "output": result.output,
        "error": result.error,
    }


# ── WebSocket step runner ─────────────────────────────────────────────────────

@app.websocket("/ws/{session_id}/{step_name}")
async def run_step_ws(websocket: WebSocket, session_id: str, step_name: str) -> None:
    origin = websocket.headers.get('origin')
    host = websocket.headers.get('host', '')
    if not _local_host(host) or (origin and origin != ('https://' if websocket.url.scheme == 'wss' else 'http://') + host):
        await websocket.close(code=1008)
        return
    await websocket.accept()

    s = _sessions.get(session_id)
    if s is None:
        await websocket.send_text(json.dumps({"type": "error", "message": "session not found"}))
        await websocket.close()
        return

    try:
        step = StepName(step_name)
    except ValueError:
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": f"unknown step {step_name!r}; valid: {[st.value for st in StepName]}",
        }))
        await websocket.close()
        return

    await websocket.send_text(json.dumps({"type": "start", "step": step.value}))

    try:
        result = await asyncio.to_thread(run_step, s, step)
        _sessions[session_id] = s
        await websocket.send_text(json.dumps({
            "type": "result",
            "step": step.value,
            "data": result,
        }))
    except StepError as exc:
        await websocket.send_text(json.dumps({
            "type": "error",
            "step": step.value,
            "message": str(exc),
        }))
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # noqa: BLE001
        await websocket.send_text(json.dumps({
            "type": "error",
            "step": step.value,
            "message": f"unexpected error: {exc}",
        }))
    finally:
        try:
            await websocket.close()
        except Exception:
            pass


from . import local_projects
local_projects.routes(app)
from . import project_settings
project_settings.routes(app)
from . import handoff
handoff.routes(app)
from . import local_jobs
local_jobs.routes(app)


# ── Static files (UI) ─────────────────────────────────────────────────────────

_STATIC = Path(__file__).parent / "static"

if _STATIC.exists():
    app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")

    @app.get("/")
    async def root() -> FileResponse:
        site = os.environ.get('AUTOSTATION_SITE_DIR')
        return FileResponse(str(Path(site) / 'index.html' if site else _STATIC / 'index.html'))
else:
    @app.get("/")
    async def root_no_ui() -> JSONResponse:
        return JSONResponse({
            "service": "AUTOSTATION Studio API",
            "version": "0.1.0",
            "docs": "/docs",
            "note": "UI not built yet — use the REST API or WebSocket directly.",
        })


@app.get('/studio')
async def studio_wizard():
    return FileResponse(_STATIC / 'index.html')


if os.environ.get('AUTOSTATION_SITE_DIR'):
    app.mount('/', StaticFiles(directory=os.environ['AUTOSTATION_SITE_DIR'], html=True), name='pages')


# ── Entry point ───────────────────────────────────────────────────────────────

def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="AUTOSTATION Studio server")
    p.add_argument("--port", type=int, default=8765, help="Port to listen on (default: 8765)")
    p.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p.add_argument("--project", type=Path, default=None,
                   help="Path to an automation project dir for extra context")
    p.add_argument("--reload", action="store_true", help="Enable uvicorn auto-reload (dev mode)")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("Studio is a local development tool; use the existing GitHub Pages and reviewed workflows for team access")
    if args.project:
        # Warm the cache with project-specific context before accepting connections.
        global _ctx_cache, _project
        _project = args.project.resolve()
        os.environ["AUTOSTATION_STUDIO_PROJECT"] = str(_project)
        _ctx_cache = None
        _get_ctx(_project)

    print(f"AUTOSTATION Studio  →  http://{args.host}:{args.port}")
    uvicorn.run(
        "automation_studio.server:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )


if __name__ == "__main__":
    main()
