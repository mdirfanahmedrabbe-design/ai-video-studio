# AI Video Production Studio

Bengali-first, chat-first AI video production studio. Backend: FastAPI + SQLite/PostgreSQL. Frontend: React + Vite + TypeScript PWA.

## Features
- Project creation with topic, length (minutes), aspect ratio, language (bn/en).
- Multi-step production pipeline: research, fact-check, script, scene plan, media, voice, overlays, edit, quality check, render.
- Permanent presenter "Chhaya / ছায়া" (black hooded faceless original character) with one free Bangla voice.
- Gemini key manager with per-agent model selection and free fallback pool (Pollinations, Kilo, OVHcloud).
- 100+ built-in skills (research, script, scenes, media, voice, overlays, quality, render, chat edit).
- Chat-based editing commands on a finished project.
- Overlays: title cards, lower thirds, captions, kinetic text, progress bars, CTA, watermark, outro.
- Integrations: MCP server, Composio, Google Drive, Dropbox (need credentials).
- PWA frontend; Android APK via Capacitor workflow.

## Routes (backend)
- `GET /v1/health`
- `GET /v1/presenter`, `PUT /v1/presenter`
- `GET/POST /v1/keys`, `POST /v1/keys/{id}/test`, `DELETE /v1/keys/{id}`, `PUT /v1/keys/consent`, `PUT /v1/keys/agents/{agent}`
- `GET /v1/skills`, `POST /v1/skills/{id}/toggle`, `POST /v1/skills/{id}/run`, `POST /v1/skills/custom`
- `POST /v1/projects`, `GET /v1/projects`, `GET /v1/projects/{id}`
- `POST /v1/projects/{id}/jobs`, `GET /v1/jobs/{id}`, `POST /v1/jobs/{id}/resume`
- `POST /v1/projects/{id}/chat`
- `GET /v1/media`, `GET /v1/integrations`, `POST /v1/integrations/{id}/connect`
- `POST /v1/mcp/rpc`

## Run backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000

## Run frontend
cd web
npm install
npm run dev

## Tests
cd backend
STUDIO_OFFLINE=1 STUDIO_WORKER_AUTOSTART=0 STUDIO_TTS_ENABLED=0 python -m pytest -q

## Docker
docker compose up -d

## Honest limits
- Free Bangla TTS has only one voice (Google Translate TTS bn).
- Realistic AI video/photo generation is not free; studio uses free stock media + original generated 2D scenes.
- Free fallback pool is not unlimited; respects each provider quota.
- Android APK workflow requires GitHub Actions and signing secrets.
- Frontend (GitHub Pages) is a static build: backend-only actions (keys, render, jobs, chat studio) need a running backend.
- Browser mode: exported WebM now mixes in Bengali narration audio from Google Translate TTS when the browser/network allows (audio element captureStream); if a chunk's audio cannot be obtained, the video is still exported and an honest Bengali note is shown. Key changes never alter presenter voice/script/scenes/timeline.
