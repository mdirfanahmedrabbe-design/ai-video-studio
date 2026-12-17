"""FastAPI application: REST API for the AI Video Production Studio.

Run locally:
  cd backend && uvicorn app.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, db, integrations, pipeline, presenter, skills, tts
from . import ffmpeg_util as ff
from .config import REPO_DIR, settings
from .key_manager import DbKeyRepo, GeminiKeyManager
from .llm import get_llm
from .security import hash_password, new_token, token_expiry, verify_password

app = FastAPI(title="AI Video Production Studio API", version=__version__,
              description="Personal AI video studio: chat -> background agents -> finished video.")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

db.init_db()
_key_manager = GeminiKeyManager(DbKeyRepo())


def key_manager() -> GeminiKeyManager:
    return _key_manager


# ------------------------------------------------------------------- auth
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def local_owner() -> dict[str, Any]:
    row = db.query_one("SELECT * FROM users WHERE username='owner'")
    if row:
        return row
    uid = "user_owner"
    db.execute("INSERT INTO users (id, username, display_name, password_hash, created_at) VALUES (?,?,?,?,?)",
               (uid, "owner", "Owner", hash_password(secrets.token_urlsafe(24)), _now()))
    row = db.query_one("SELECT * FROM users WHERE id=?", (uid,))
    assert row is not None
    return row


def _user_from_token(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    row = db.query_one(
        "SELECT s.expires_at, u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?", (token,))
    if not row:
        return None
    if row["expires_at"] < _now():
        return None
    return row


def current_user(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    if token:
        user = _user_from_token(token)
        if not user:
            raise HTTPException(status_code=401, detail="Invalid or expired session token")
        return user
    if settings.auth_required:
        raise HTTPException(status_code=401, detail="Login required (STUDIO_AUTH_REQUIRED=true)")
    return local_owner()


class RegisterIn(BaseModel):
    username: str = Field(min_length=2, max_length=40, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=6, max_length=200)
    display_name: str | None = None


class LoginIn(BaseModel):
    username: str
    password: str


@app.post("/v1/auth/register")
def auth_register(body: RegisterIn) -> dict[str, Any]:
    if db.query_one("SELECT id FROM users WHERE username=?", (body.username,)):
        raise HTTPException(status_code=409, detail="username already exists")
    uid = "user_" + secrets.token_hex(6)
    db.execute("INSERT INTO users (id, username, display_name, password_hash, created_at) VALUES (?,?,?,?,?)",
               (uid, body.username, body.display_name or body.username, hash_password(body.password), _now()))
    return _issue_session(uid, body.username)


@app.post("/v1/auth/login")
def auth_login(body: LoginIn) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM users WHERE username=?", (body.username,))
    if not row or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Wrong username or password")
    return _issue_session(row["id"], row["username"])


def _issue_session(user_id: str, username: str) -> dict[str, Any]:
    token = new_token()
    db.execute("INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?,?,?,?)",
               (token, user_id, _now(), token_expiry(30)))
    return {"token": token, "user": {"id": user_id, "username": username}, "expires_in_days": 30}


@app.get("/v1/auth/session")
def auth_session(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"user": {"id": user["id"], "username": user["username"], "display_name": user.get("display_name")},
            "auth_required": settings.auth_required}


@app.post("/v1/auth/logout")
def auth_logout(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    if authorization and authorization.lower().startswith("bearer "):
        db.execute("DELETE FROM sessions WHERE token=?", (authorization.split(" ", 1)[1].strip(),))
    return {"ok": True}


# ----------------------------------------------------------------- health
@app.get("/v1/health")
def health() -> dict[str, Any]:
    try:
        ff.ffmpeg_bin()
        ffmpeg_ok = True
    except Exception:
        ffmpeg_ok = False
    return {
        "ok": True, "version": __version__, "mode": "offline" if settings.offline else "online",
        "ffmpeg": ffmpeg_ok, "auth_required": settings.auth_required,
        "tts_enabled": settings.tts_enabled and not settings.offline,
        "free_pool": settings.llm_free_pool if not settings.offline else [],
        "paid_features_require_consent": True,
        "limits": {
            "realistic_ai_video_free": False,
            "free_bangla_tts_voices": 1,
            "render": "FFmpeg H.264 + AAC, no watermark",
        },
    }


# ------------------------------------------------------------------- keys
class KeyAddIn(BaseModel):
    api_key: str = Field(min_length=8, max_length=300)
    label: str = ""
    tier: str = "free"


class ConsentIn(BaseModel):
    enabled: bool


class AgentModelIn(BaseModel):
    model: str
    key_id: str | None = None


@app.get("/v1/keys")
def keys_list(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    km = key_manager()
    return {
        "keys": km.list_keys(user["id"]),
        "paid_consent": km.get_paid_consent(user["id"]),
        "agent_models": km.get_agent_models(user["id"]),
        "agents": list(pipeline.__dict__.get("AGENTS", [])) or ["research", "script", "scene", "visual", "quality", "orchestrator"],
        "free_pool": {
            "providers": settings.llm_free_pool,
            "note": "Keyless free fallback pool behind Gemini. Each provider has its own free quota; it is not unlimited free use.",
            "models": {"pollinations": [settings.pollinations_text_model], "kilo": settings.kilo_free_models, "ovhcloud": [settings.ovh_model]},
        },
        "policy_note": "Keys are encrypted on the server and never sent back to the browser. Switching keys or models never changes the presenter voice, script, scenes or timeline.",
    }


@app.post("/v1/keys")
def keys_add(body: KeyAddIn, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        return key_manager().add_key(user["id"], body.api_key, body.label, body.tier)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/v1/keys/{key_id}")
def keys_remove(key_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    key_manager().remove_key(user["id"], key_id)
    return {"ok": True}


@app.post("/v1/keys/{key_id}/test")
def keys_test(key_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        return key_manager().test_key(user["id"], key_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="key not found") from exc


@app.put("/v1/keys/consent")
def keys_consent(body: ConsentIn, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"paid_consent": key_manager().set_paid_consent(user["id"], body.enabled)}


@app.put("/v1/keys/agents/{agent}")
def keys_agent_model(agent: str, body: AgentModelIn, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        return {"agent": agent, **key_manager().set_agent_model(user["id"], agent, body.model, body.key_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# -------------------------------------------------------------- presenter
@app.get("/v1/presenter")
def presenter_get(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"presenter": presenter.get_presenter(user["id"]), "tts_voices": tts.voices()}


@app.put("/v1/presenter")
def presenter_put(profile: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"presenter": presenter.save_presenter(user["id"], profile)}


# -------------------------------------------------------------------- TTS
class TTSIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    language: str = "bn"


@app.get("/v1/tts/voices")
def tts_voices() -> dict[str, Any]:
    return {"voices": tts.voices(), "note": "Only one free Bangla voice is available (Google Translate TTS)."}


@app.post("/v1/tts")
def tts_synthesize(body: TTSIn) -> Response:
    if settings.offline:
        raise HTTPException(status_code=503, detail="TTS is disabled in offline mode")
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "speech.mp3"
        try:
            tts.synthesize_mp3(body.text, dest, "bn" if body.language.startswith("bn") else "en")
        except tts.TTSQuotaError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except tts.TTSNetworkError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        data = dest.read_bytes()
    return Response(content=data, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


# --------------------------------------------------------------- projects
class ProjectIn(BaseModel):
    prompt: str | None = None
    topic: str | None = None
    title: str | None = None
    language: str = "bn"
    length_minutes: int = 5
    aspect_ratio: str = "16:9"
    render_height: int | None = None


class ProjectPatch(BaseModel):
    title: str | None = None
    render_height: int | None = None


class JobIn(BaseModel):
    action: str = "run"


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


@app.post("/v1/projects")
def projects_create(body: ProjectIn, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    topic = (body.topic or body.prompt or "").strip()
    # "বাংলায় ৮ মিনিটের ভিডিও বানাও: সমুদ্রের গভীরতা" -> topic after ':' if no explicit topic
    if body.prompt and not body.topic and ":" in body.prompt:
        topic = body.prompt.split(":", 1)[1].strip() or topic
    try:
        project = pipeline.create_project(user["id"], {
            "title": body.title or topic, "topic": topic, "prompt": body.prompt or topic,
            "language": body.language, "length_minutes": body.length_minutes, "aspect_ratio": body.aspect_ratio,
        })
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if body.render_height in (720, 1080):
        project["data"]["render_height"] = body.render_height
        pipeline.save_project_data(project["id"], project["data"])
    return project


@app.get("/v1/projects")
def projects_list(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"projects": pipeline.list_projects(user["id"])}


@app.get("/v1/projects/{project_id}")
def projects_get(project_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    project = pipeline.get_project(user["id"], project_id)
    if not project:
        raise HTTPException(status_code=404, detail="project not found")
    return project


@app.patch("/v1/projects/{project_id}")
def projects_patch(project_id: str, body: ProjectPatch, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    project = pipeline.get_project(user["id"], project_id)
    if not project:
        raise HTTPException(status_code=404, detail="project not found")
    if body.title:
        db.execute("UPDATE projects SET title=? WHERE id=?", (body.title[:160], project_id))
    if body.render_height in (720, 1080):
        data = project["data"]
        data["render_height"] = body.render_height
        pipeline.save_project_data(project_id, data)
    return pipeline.get_project(user["id"], project_id) or {}


@app.delete("/v1/projects/{project_id}")
def projects_delete(project_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    project = pipeline.get_project(user["id"], project_id)
    if not project:
        raise HTTPException(status_code=404, detail="project not found")
    for table in ("step_results", "jobs", "chat_messages"):
        if table == "step_results":
            db.execute("DELETE FROM step_results WHERE job_id IN (SELECT id FROM jobs WHERE project_id=?)", (project_id,))
        else:
            db.execute(f"DELETE FROM {table} WHERE project_id=?", (project_id,))
    db.execute("DELETE FROM assets WHERE project_id=?", (project_id,))
    db.execute("DELETE FROM projects WHERE id=?", (project_id,))
    return {"ok": True}


@app.post("/v1/projects/{project_id}/jobs")
def projects_create_job(project_id: str, body: JobIn | None = Body(default=None),
                        user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    action = (body.action if body else "run") or "run"
    if action not in ("run", "render_only"):
        raise HTTPException(status_code=422, detail="action must be 'run' or 'render_only'")
    try:
        return pipeline.create_job(user["id"], project_id, action)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="project not found") from exc


@app.post("/v1/projects/{project_id}/chat")
def projects_chat(project_id: str, body: ChatIn, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        return pipeline.apply_chat_edit(user["id"], project_id, body.message)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="project not found") from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/v1/projects/{project_id}/messages")
def projects_messages(project_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    project = pipeline.get_project(user["id"], project_id)
    if not project:
        raise HTTPException(status_code=404, detail="project not found")
    return {"messages": pipeline.list_chat_messages(project_id)}


@app.get("/v1/jobs/{job_id}")
def jobs_get(job_id: str, results: bool = Query(default=True), user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    job = pipeline.get_job(user["id"], job_id, include_results=results)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    return job


@app.post("/v1/jobs/{job_id}/resume")
def jobs_resume(job_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        return pipeline.resume_job(user["id"], job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="job not found") from exc


# ----------------------------------------------------------------- skills
class ToggleIn(BaseModel):
    enabled: bool


class SkillRunIn(BaseModel):
    inputs: dict[str, Any] = Field(default_factory=dict)


class CustomSkillIn(BaseModel):
    manifest: dict[str, Any]
    enabled: bool = False


class CustomImportIn(BaseModel):
    payload: Any


def _skill_error(exc: Exception) -> HTTPException:
    if isinstance(exc, skills.UnsafePermissionError):
        return HTTPException(status_code=422, detail={"error": "unsafe_permission", "message": str(exc)})
    if isinstance(exc, skills.SkillNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, skills.SkillDisabled):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, skills.SkillError):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


@app.get("/v1/skills")
def skills_list(category: str | None = None, q: str | None = None, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return skills.list_skills(user["id"], category, q)


@app.get("/v1/skills/custom/export")
def skills_export(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return skills.export_custom_skills(user["id"])


@app.post("/v1/skills/custom/import")
def skills_import(body: CustomImportIn, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        return skills.import_custom_skills(user["id"], body.payload)
    except Exception as exc:
        raise _skill_error(exc) from exc


@app.post("/v1/skills/custom")
def skills_custom_add(body: CustomSkillIn, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        return skills.add_custom_skill(user["id"], body.manifest, body.enabled)
    except Exception as exc:
        raise _skill_error(exc) from exc


@app.put("/v1/skills/custom/{skill_id}")
def skills_custom_update(skill_id: str, body: CustomSkillIn, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        return skills.update_custom_skill(user["id"], skill_id, body.manifest)
    except Exception as exc:
        raise _skill_error(exc) from exc


@app.delete("/v1/skills/custom/{skill_id}")
def skills_custom_delete(skill_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        skills.delete_custom_skill(user["id"], skill_id)
        return {"ok": True}
    except Exception as exc:
        raise _skill_error(exc) from exc


@app.delete("/v1/skills/{skill_id}")
def skills_delete_alias(skill_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        skills.delete_custom_skill(user["id"], skill_id)
        return {"ok": True}
    except Exception as exc:
        raise _skill_error(exc) from exc


@app.get("/v1/skills/{skill_id}")
def skills_get(skill_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        return skills.get_skill_meta(user["id"], skill_id)
    except Exception as exc:
        raise _skill_error(exc) from exc


@app.post("/v1/skills/{skill_id}/toggle")
def skills_toggle(skill_id: str, body: ToggleIn, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        return skills.set_enabled(user["id"], skill_id, body.enabled)
    except Exception as exc:
        raise _skill_error(exc) from exc


@app.post("/v1/skills/{skill_id}/run")
def skills_run(skill_id: str, body: SkillRunIn, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        return skills.run_skill(user["id"], skill_id, body.inputs)
    except Exception as exc:
        raise _skill_error(exc) from exc


@app.post("/v1/skills/{skill_id}/test")
def skills_test(skill_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return skills.run_test(user["id"], skill_id)


# ------------------------------------------------------------ files (media)
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.\-]+$")


@app.get("/v1/files/renders/{name}")
def files_render(name: str) -> FileResponse:
    if not _SAFE_NAME.match(name) or ".." in name:
        raise HTTPException(status_code=400, detail="bad filename")
    path = (settings.data_dir / "renders" / name).resolve()
    if not path.exists():
        raise HTTPException(status_code=404, detail="file not found")
    return FileResponse(path, media_type="video/mp4", filename=name)


@app.get("/v1/files/project/{project_id}/{rel_path:path}")
def files_project(project_id: str, rel_path: str) -> FileResponse:
    if not _SAFE_NAME.match(project_id) or ".." in rel_path:
        raise HTTPException(status_code=400, detail="bad path")
    base = (settings.data_dir / "projects" / project_id).resolve()
    path = (base / rel_path).resolve()
    if base not in path.parents or not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="file not found")
    media_type = "application/octet-stream"
    suffix = path.suffix.lower()
    if suffix in (".jpg", ".jpeg"):
        media_type = "image/jpeg"
    elif suffix == ".png":
        media_type = "image/png"
    elif suffix == ".wav":
        media_type = "audio/wav"
    elif suffix == ".mp3":
        media_type = "audio/mpeg"
    elif suffix == ".mp4":
        media_type = "video/mp4"
    return FileResponse(path, media_type=media_type)


# ----------------------------------------------------------- integrations
def _public_base(request: Request) -> str:
    if settings.public_url:
        return settings.public_url
    return str(request.base_url).rstrip("/")


@app.get("/v1/integrations")
def integrations_list(request: Request, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"connectors": integrations.list_connectors(user["id"]), "public_base": _public_base(request),
            "security_rules": {
                "bn": ["শুধু ন্যূনতম OAuth স্কোপ নেওয়া হয় (drive.file ইত্যাদি)।", "প্রতিটি সংযোগে আপনাকে অনুমতি দিতে হয়; টোকেন এনক্রিপ্ট করে সার্ভারে রাখা হয়।", "কোনো ক্রেডেনশিয়াল ছাড়া সংযোগ কখনো 'connected' দেখানো হয় না।"],
                "en": ["Only minimal OAuth scopes are requested (drive.file, etc.).", "You approve every connection; tokens are encrypted on the server.", "A connector is never shown as connected without your credentials."],
            }}


@app.post("/v1/integrations/{connector_id}/connect")
def integrations_connect(connector_id: str, request: Request, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    try:
        url = integrations.connect_url(user["id"], connector_id, _public_base(request))
    except integrations.NeedsCredentials as exc:
        return JSONResponse(status_code=409, content={
            "connected": False, "needs_credentials": True, "connector": connector_id,
            "required_env": exc.connector.get("required_env", []), "setup": exc.connector.get("setup", []),
            "message": "This connector needs your account credentials. Routes are ready and waiting for them.",
        })
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="connector not found") from exc
    return {"connect_url": url, "scopes": integrations.OAUTH_SCOPES.get(connector_id, [])}


@app.get("/v1/integrations/{connector_id}/callback")
def integrations_callback(connector_id: str, request: Request, code: str = "", state: str = "",
                          error: str = "", user: dict[str, Any] = Depends(current_user)) -> JSONResponse:
    if error:
        return JSONResponse(status_code=400, content={"connected": False, "error": error})
    if not code or not state:
        return JSONResponse(status_code=400, content={"connected": False, "error": "missing code or state"})
    try:
        result = integrations.handle_callback(user["id"], connector_id, code, state, _public_base(request))
    except Exception as exc:
        return JSONResponse(status_code=400, content={"connected": False, "error": str(exc)})
    return JSONResponse(content={**result, "message": "Connected. You can close this tab and return to the studio."})


@app.delete("/v1/integrations/{connector_id}")
def integrations_disconnect(connector_id: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    integrations.disconnect(user["id"], connector_id)
    return {"ok": True}


class McpServerIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    url: str = Field(min_length=8, max_length=500)
    transport: str = "http"


@app.post("/v1/integrations/mcp/servers")
def mcp_add_server(body: McpServerIn, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    if not body.url.startswith("https://") and not body.url.startswith("http://localhost"):
        raise HTTPException(status_code=422, detail="MCP server URL must use https:// (or http://localhost)")
    servers = db.get_setting(user["id"], "mcp_servers", None)
    if servers is None:
        try:
            servers = json.loads(settings.mcp_servers_json or "[]")
        except Exception:
            servers = []
    servers = [s for s in servers if s.get("name") != body.name]
    servers.append({"name": body.name, "url": body.url, "transport": body.transport, "added_at": _now()})
    db.set_setting(user["id"], "mcp_servers", servers)
    return {"servers": servers}


@app.delete("/v1/integrations/mcp/servers/{name}")
def mcp_remove_server(name: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    servers = db.get_setting(user["id"], "mcp_servers", []) or []
    servers = [s for s in servers if s.get("name") != name]
    db.set_setting(user["id"], "mcp_servers", servers)
    return {"servers": servers}


@app.get("/v1/mcp/tools")
def mcp_tools_list() -> dict[str, Any]:
    return {"tools": integrations.mcp_tools()}


@app.post("/v1/mcp/rpc")
def mcp_rpc(body: dict[str, Any] = Body(...), authorization: str | None = Header(default=None)) -> JSONResponse:
    """Minimal MCP (JSON-RPC 2.0 over HTTP) endpoint exposing studio tools."""
    rpc_id = body.get("id")
    method = body.get("method")
    params = body.get("params") or {}

    def ok(result: Any) -> JSONResponse:
        return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "result": result})

    def err(code: int, message: str) -> JSONResponse:
        return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "error": {"code": code, "message": message}})

    try:
        user = current_user(authorization)
    except HTTPException as exc:
        return err(-32001, str(exc.detail))
    uid = user["id"]
    if method == "initialize":
        return ok({"protocolVersion": "2024-11-05", "serverInfo": {"name": "ai-video-production-studio", "version": __version__},
                   "capabilities": {"tools": {}}})
    if method in ("notifications/initialized", "ping"):
        return ok({})
    if method == "tools/list":
        return ok({"tools": integrations.mcp_tools()})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "studio.create_project":
                project = pipeline.create_project(uid, {"topic": args.get("topic"), "language": args.get("language", "bn"),
                                                        "length_minutes": args.get("length_minutes", 5),
                                                        "aspect_ratio": args.get("aspect_ratio", "16:9")})
                job = pipeline.create_job(uid, project["id"], "run")
                result: Any = {"project_id": project["id"], "job_id": job["id"], "state": job["state"]}
            elif name == "studio.get_job":
                job = pipeline.get_job(uid, str(args.get("job_id")), include_results=False)
                if not job:
                    raise ValueError("job not found")
                result = {"job": job}
            elif name == "studio.resume_job":
                result = {"job": pipeline.resume_job(uid, str(args.get("job_id")))}
            elif name == "studio.list_projects":
                result = {"projects": pipeline.list_projects(uid)}
            elif name == "studio.list_skills":
                result = skills.list_skills(uid, args.get("category"))
            elif name == "studio.run_skill":
                result = skills.run_skill(uid, str(args.get("skill_id")), args.get("inputs") or {})
            else:
                return err(-32601, f"unknown tool {name}")
        except Exception as exc:
            return ok({"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True})
        return ok({"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, default=str)[:20000]}], "structuredContent": result})
    return err(-32601, f"method not found: {method}")


# ---------------------------------------------------------- static frontend
@app.on_event("startup")
def _startup() -> None:
    pipeline.worker_startup_recovery()
    if settings.worker_autostart:
        pipeline.ensure_worker()


_DIST = REPO_DIR / "web" / "dist"
if _DIST.exists():
    app.mount("/", StaticFiles(directory=str(_DIST), html=True), name="web")
