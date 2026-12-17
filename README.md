# AI Video Production Studio

Bengali-first AI video production studio. Backend (FastAPI) + React/Vite PWA frontend.

## Features
- 10-step pipeline: research, fact check, script, scene plan, media, voice, overlays, edit, quality check, render.
- Gemini key manager with multiple keys, cooldowns, per-agent model selection, paid-tier consent.
- Free Bangla TTS via Google Translate TTS (bn-BD, female voice only).
- Presenter "ছায়া" (black hooded faceless) — permanent voice id.
- Chat edit commands: replace/remove scene, voice speed, animated counter, quote card.
- 100+ built-in skills (text animation, QC, overlays, etc.).
- MCP server exposing studio tools; Composio/Google Drive/Dropbox connectors (need credentials).

## Routes (frontend, HashRouter)
- / (Studio)
- /keys (Keys)
- /skills (Skills)
- /media (Media)
- /integrations (Integrations)

## Run (backend)
```
cd backend
pip install -r requirements.txt
STUDIO_OFFLINE=1 STUDIO_WORKER_AUTOSTART=0 STUDIO_TTS_ENABLED=0 python -m uvicorn app.main:app --reload
```

## Run (frontend)
```
cd web
npm ci
npm run build
npm run dev
```

## Honest limits
- Frontend is a thin English skeleton: Studio has topic/minutes/aspect only; Keys/Skills/Media/Integrations are small.
- Missing UI: chat edit panel, overlays editor, media license UI, render preview, scene thumbnails, animated counter preview.
- Backend required for render, TTS, key storage, jobs.
- Free TTS: only Google Translate TTS bn-BD female voice.
- No real AI video generation (realistic_ai_video_free=false).
