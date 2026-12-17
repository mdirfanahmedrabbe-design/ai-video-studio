"""Runtime configuration for AI Video Production Studio backend.

All values come from environment variables (or a .env file in the repo root).
No real secrets are stored in the repository.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent


def _load_dotenv() -> None:
    for candidate in (REPO_DIR / ".env", BACKEND_DIR / ".env"):
        if not candidate.exists():
            continue
        for raw in candidate.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


_load_dotenv()


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Settings:
    def __init__(self) -> None:
        self.data_dir = Path(os.environ.get("STUDIO_DATA_DIR", str(REPO_DIR / "data"))).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.database_url = os.environ.get("STUDIO_DATABASE_URL", f"sqlite:///{self.data_dir / 'studio.db'}")
        self.redis_url = os.environ.get("STUDIO_REDIS_URL", "")
        self.secret_key = os.environ.get("STUDIO_SECRET_KEY", "")
        if not self.secret_key:
            key_file = self.data_dir / "secret.key"
            if key_file.exists():
                self.secret_key = key_file.read_text(encoding="utf-8").strip()
            else:
                self.secret_key = secrets.token_urlsafe(48)
                key_file.write_text(self.secret_key, encoding="utf-8")
                try:
                    os.chmod(key_file, 0o600)
                except OSError:
                    pass
        self.public_url = os.environ.get("STUDIO_PUBLIC_URL", "").rstrip("/")
        origins = os.environ.get("STUDIO_CORS_ORIGINS", "*")
        self.cors_origins = [o.strip() for o in origins.split(",") if o.strip()]
        self.offline = _bool("STUDIO_OFFLINE", False)
        self.auth_required = _bool("STUDIO_AUTH_REQUIRED", False)
        self.render_height = int(os.environ.get("STUDIO_RENDER_HEIGHT", "1080"))
        self.render_fps = int(os.environ.get("STUDIO_RENDER_FPS", "25"))
        self.render_preset = os.environ.get("STUDIO_RENDER_PRESET", "veryfast")
        self.render_crf = int(os.environ.get("STUDIO_RENDER_CRF", "23"))
        self.tts_enabled = _bool("STUDIO_TTS_ENABLED", True)
        self.stock_enabled = _bool("STUDIO_STOCK_ENABLED", True)
        self.ai_images_enabled = _bool("STUDIO_AI_IMAGES_ENABLED", True)
        self.llm_free_pool = [
            p.strip()
            for p in os.environ.get(
                "STUDIO_LLM_FREE_POOL", "pollinations,kilo,ovhcloud"
            ).split(",")
            if p.strip()
        ]
        self.max_background_workers = int(os.environ.get("STUDIO_WORKERS", "2"))
        self.worker_autostart = _bool("STUDIO_WORKER_AUTOSTART", True)
        # Free model endpoints (keyless). Overridable so the owner can swap them.
        self.pollinations_text_url = os.environ.get(
            "POLLINATIONS_TEXT_URL", "https://text.pollinations.ai/openai"
        )
        self.pollinations_text_model = os.environ.get("POLLINATIONS_TEXT_MODEL", "openai")
        self.pollinations_image_url = os.environ.get(
            "POLLINATIONS_IMAGE_URL", "https://image.pollinations.ai/prompt"
        )
        self.kilo_gateway_url = os.environ.get(
            "KILO_GATEWAY_URL", "https://api.kilo.ai/api/gateway/chat/completions"
        )
        self.kilo_free_models = [
            m.strip()
            for m in os.environ.get(
                "KILO_FREE_MODELS", "kilo-auto/free,upstage/solar-mini-4-5-free"
            ).split(",")
            if m.strip()
        ]
        self.ovh_url = os.environ.get(
            "OVH_AI_URL", "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/chat/completions"
        )
        self.ovh_model = os.environ.get("OVH_AI_MODEL", "Meta-Llama-3_3-70B-Instruct")
        self.tts_url = os.environ.get("STUDIO_TTS_URL", "https://translate.google.com/translate_tts")
        self.tts_timeout = float(os.environ.get("STUDIO_TTS_TIMEOUT", "20"))
        self.http_timeout = float(os.environ.get("STUDIO_HTTP_TIMEOUT", "45"))
        self.wiki_user_agent = os.environ.get(
            "STUDIO_WIKI_USER_AGENT", "AIVideoProductionStudio/1.0 (personal studio; contact: owner)"
        )
        # Integration credentials (all optional; connections are reported as
        # "needs_credentials" until the owner provides them).
        self.google_client_id = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "")
        self.google_client_secret = os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "")
        self.dropbox_app_key = os.environ.get("DROPBOX_APP_KEY", "")
        self.dropbox_app_secret = os.environ.get("DROPBOX_APP_SECRET", "")
        self.composio_api_key = os.environ.get("COMPOSIO_API_KEY", "")
        self.mcp_servers_json = os.environ.get("STUDIO_MCP_SERVERS", "[]")
        self.assets_dir = BACKEND_DIR / "assets"
        self.font_regular = self.assets_dir / "fonts" / "NotoSansBengali-Regular.ttf"
        self.font_bold = self.assets_dir / "fonts" / "NotoSansBengali-Bold.ttf"
        self.uploads_dir = self.data_dir / "files"
        self.uploads_dir.mkdir(parents=True, exist_ok=True)


settings = Settings()
