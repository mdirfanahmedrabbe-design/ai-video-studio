"""Integrations: MCP, Composio and connected accounts (Google Drive, Dropbox).

A connector is NEVER reported as connected without real credentials and a
completed OAuth flow. When credentials are missing, the API returns
needs_credentials=True with the exact environment variables to set and the
routes that are already wired and waiting.
"""
from __future__ import annotations

import json
import secrets
import urllib.parse
from datetime import datetime, timezone
from typing import Any

from . import db
from .config import settings
from .security import decrypt_secret, encrypt_secret, verify_signed

STUDIO_MCP_TOOLS = [
    {"name": "studio.create_project", "description": "Create a video project and start the production job.",
     "inputSchema": {"type": "object", "required": ["topic"], "properties": {"topic": {"type": "string"}, "length_minutes": {"type": "integer"}, "language": {"type": "string"}, "aspect_ratio": {"type": "string"}}}},
    {"name": "studio.get_job", "description": "Get job state, checkpoint and step results.", "inputSchema": {"type": "object", "required": ["job_id"], "properties": {"job_id": {"type": "string"}}}},
    {"name": "studio.resume_job", "description": "Resume a paused or resumable job from the first unfinished task.", "inputSchema": {"type": "object", "required": ["job_id"], "properties": {"job_id": {"type": "string"}}}},
    {"name": "studio.list_projects", "description": "List studio projects.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "studio.list_skills", "description": "List the built-in and custom skills.", "inputSchema": {"type": "object", "properties": {"category": {"type": "string"}}}},
    {"name": "studio.run_skill", "description": "Run one skill with inputs.", "inputSchema": {"type": "object", "required": ["skill_id", "inputs"], "properties": {"skill_id": {"type": "string"}, "inputs": {"type": "object"}}}},
]

OAUTH_SCOPES = {
    "google_drive": ["https://www.googleapis.com/auth/drive.file"],
    "dropbox": ["files.content.write", "files.content.read", "account_info.read"],
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def list_connectors(user_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    # MCP servers
    try:
        servers = json.loads(settings.mcp_servers_json or "[]")
        if not isinstance(servers, list):
            servers = []
    except Exception:
        servers = []
    stored_servers = db.get_setting(user_id, "mcp_servers", None)
    if stored_servers is not None:
        servers = stored_servers
    out.append({
        "id": "mcp", "name": {"bn": "MCP সার্ভার", "en": "MCP servers"},
        "description": {"bn": "MCP (Model Context Protocol) ক্লায়েন্ট/সার্ভার। এই স্টুডিও নিজেই একটি MCP টুল সার্ভার দেয় এবং যেকোনো MCP সার্ভারের সাথে যুক্ত হতে পারে।",
                        "en": "MCP (Model Context Protocol) client/server. The studio exposes its own MCP tool server and can connect to MCP servers you configure."},
        "status": "connected" if servers else "ready",
        "needs_credentials": False,
        "servers": servers,
        "studio_mcp_endpoint": "/v1/mcp/rpc",
        "scopes": [],
        "setup": ["Add an MCP server URL (https) below, or point any MCP client to POST /v1/mcp/rpc."],
    })

    composio_key = bool(settings.composio_api_key)
    composio_connected = bool(db.get_setting(user_id, "integration:composio"))
    out.append({
        "id": "composio", "name": {"bn": "Composio", "en": "Composio"},
        "description": {"bn": "Composio দিয়ে বহু অ্যাপের অ্যাকাউন্ট সংযোগ (Gmail, Drive, Dropbox ইত্যাদি)। কী ছাড়া সংযোগ করা সম্ভব নয়।",
                        "en": "Connect many app accounts through Composio (Gmail, Drive, Dropbox and more). Cannot connect without your key."},
        "status": "connected" if (composio_key and composio_connected) else ("configured" if composio_key else "needs_credentials"),
        "needs_credentials": not composio_key,
        "required_env": [] if composio_key else ["COMPOSIO_API_KEY"],
        "scopes": [],
        "setup": ["Set COMPOSIO_API_KEY in the backend .env, restart, then connect accounts from Composio."],
    })

    drive_creds = bool(settings.google_client_id and settings.google_client_secret)
    drive_token = db.get_setting(user_id, "oauth:google_drive")
    out.append({
        "id": "google_drive", "name": {"bn": "Google Drive", "en": "Google Drive"},
        "description": {"bn": "Google Drive থেকে অ্যাসেট আমদানি ও ফাইনাল ভিডিও রপ্তানি। আপনার Google অ্যাকাউন্ট ও OAuth সম্মতি ছাড়া কাজ করবে না।",
                        "en": "Import assets from Google Drive and export the final video. Needs your Google account and OAuth approval."},
        "status": "connected" if (drive_creds and drive_token) else ("configured" if drive_creds else "needs_credentials"),
        "needs_credentials": not drive_creds,
        "required_env": [] if drive_creds else ["GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET"],
        "scopes": OAUTH_SCOPES["google_drive"],
        "connect_url": "/v1/integrations/google_drive/connect",
        "callback_url": "/v1/integrations/google_drive/callback",
        "setup": ["Create an OAuth client (Web) in Google Cloud Console.",
                  "Add the callback URL: <backend>/v1/integrations/google_drive/callback",
                  "Set GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET in the backend .env.",
                  "Press Connect and approve the drive.file scope (only files this app creates/opens)."],
    })

    dropbox_creds = bool(settings.dropbox_app_key and settings.dropbox_app_secret)
    dropbox_token = db.get_setting(user_id, "oauth:dropbox")
    out.append({
        "id": "dropbox", "name": {"bn": "Dropbox", "en": "Dropbox"},
        "description": {"bn": "Dropbox থেকে অ্যাসেট আমদানি ও ভিডিও রপ্তানি। আপনার Dropbox অ্যাপ কী ও অনুমতি ছাড়া সংযোগ সম্ভব নয়।",
                        "en": "Import assets from Dropbox and export the video. Needs your Dropbox app keys and approval."},
        "status": "connected" if (dropbox_creds and dropbox_token) else ("configured" if dropbox_creds else "needs_credentials"),
        "needs_credentials": not dropbox_creds,
        "required_env": [] if dropbox_creds else ["DROPBOX_APP_KEY", "DROPBOX_APP_SECRET"],
        "scopes": OAUTH_SCOPES["dropbox"],
        "connect_url": "/v1/integrations/dropbox/connect",
        "callback_url": "/v1/integrations/dropbox/callback",
        "setup": ["Create an app in the Dropbox App Console (Scoped access, Full Dropbox or App folder).",
                  "Add the redirect URI: <backend>/v1/integrations/dropbox/callback",
                  "Set DROPBOX_APP_KEY and DROPBOX_APP_SECRET in the backend .env.",
                  "Press Connect and approve the listed scopes."],
    })
    return out


def get_connector(user_id: str, connector_id: str) -> dict[str, Any] | None:
    return next((c for c in list_connectors(user_id) if c["id"] == connector_id), None)


class NeedsCredentials(Exception):
    def __init__(self, connector: dict[str, Any]) -> None:
        super().__init__("needs credentials")
        self.connector = connector


def connect_url(user_id: str, connector_id: str, public_base: str) -> str:
    conn = get_connector(user_id, connector_id)
    if not conn:
        raise KeyError(connector_id)
    if conn["needs_credentials"]:
        raise NeedsCredentials(conn)
    state = f"{user_id}:{secrets.token_urlsafe(8)}"
    from .security import sign_value
    signed_state = sign_value(state)
    if connector_id == "google_drive":
        redirect = f"{public_base}/v1/integrations/google_drive/callback"
        params = {
            "client_id": settings.google_client_id, "redirect_uri": redirect, "response_type": "code",
            "scope": " ".join(OAUTH_SCOPES["google_drive"]), "access_type": "offline", "prompt": "consent",
            "state": signed_state, "include_granted_scopes": "true",
        }
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)
    if connector_id == "dropbox":
        redirect = f"{public_base}/v1/integrations/dropbox/callback"
        params = {
            "client_id": settings.dropbox_app_key, "redirect_uri": redirect, "response_type": "code",
            "token_access_type": "offline", "state": signed_state,
        }
        return "https://www.dropbox.com/oauth2/authorize?" + urllib.parse.urlencode(params)
    raise KeyError(connector_id)


def handle_callback(user_id: str, connector_id: str, code: str, state: str, public_base: str) -> dict[str, Any]:
    """Exchange the OAuth code for tokens and store them encrypted."""
    import httpx

    raw_state = verify_signed(state or "")
    if not raw_state or not raw_state.startswith(user_id + ":"):
        raise ValueError("Invalid OAuth state")
    if connector_id == "google_drive":
        resp = httpx.post("https://oauth2.googleapis.com/token", data={
            "code": code, "client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
            "redirect_uri": f"{public_base}/v1/integrations/google_drive/callback", "grant_type": "authorization_code",
        }, timeout=20)
        if resp.status_code != 200:
            raise ValueError(f"Google token exchange failed: HTTP {resp.status_code}")
        data = resp.json()
    elif connector_id == "dropbox":
        resp = httpx.post("https://api.dropboxapi.com/oauth2/token", data={
            "code": code, "client_id": settings.dropbox_app_key, "client_secret": settings.dropbox_app_secret,
            "redirect_uri": f"{public_base}/v1/integrations/dropbox/callback", "grant_type": "authorization_code",
        }, timeout=20)
        if resp.status_code != 200:
            raise ValueError(f"Dropbox token exchange failed: HTTP {resp.status_code}")
        data = resp.json()
    else:
        raise KeyError(connector_id)
    token_payload = {
        "access_token": encrypt_secret(data.get("access_token", "")),
        "refresh_token": encrypt_secret(data["refresh_token"]) if data.get("refresh_token") else None,
        "scope": data.get("scope", ""),
        "connected_at": _now(),
    }
    db.set_setting(user_id, f"oauth:{connector_id}", token_payload)
    return {"connected": True, "connector": connector_id, "scope": token_payload["scope"]}


def disconnect(user_id: str, connector_id: str) -> None:
    db.set_setting(user_id, f"oauth:{connector_id}", None)


def provider_access_token(user_id: str, connector_id: str) -> str | None:
    payload = db.get_setting(user_id, f"oauth:{connector_id}")
    if not payload or not payload.get("access_token"):
        return None
    return decrypt_secret(payload["access_token"])


def mcp_tools() -> list[dict[str, Any]]:
    return STUDIO_MCP_TOOLS
