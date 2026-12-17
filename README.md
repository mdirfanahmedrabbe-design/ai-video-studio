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
- Bengali-first responsive UI with graceful backend-unavailable note on static hosting.

## Routes (frontend, HashRouter)
- / (Studio)
- /keys (Keys)
- /skills (Skills)
- /media (Media)
- /overlays (Overlays)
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
npm install
npm run build
npm run dev
```

## Fonts
No large font binaries are committed. The UI uses system Bengali-capable fonts (Noto Sans Bengali / system fallback). If a build step needs downloaded fonts, fetch them from a stable source (e.g. Google Fonts) during CI instead of committing binaries. The CSS does not require a bundled font file.

## Android
`.github/workflows/android.yml` builds a debug APK (no signing secrets required) via Capacitor. It runs `npm install`, `npm run build`, `npx cap add android`, `npx cap sync android`, then `./gradlew assembleDebug` and uploads `app-debug`. Capacitor packages are listed in web/package.json devDependencies.

## Honest limits
- Backend required for render, TTS, key storage, jobs, chat edit, overlays, skills test.
- On static hosting (GitHub Pages) backend-dependent screens show an honest Bengali note; no fake results.
- MCP/Composio/OAuth connectors require a deployed backend server.
- Free TTS: only Google Translate TTS bn-BD female voice.
- No real AI video generation (realistic_ai_video_free=false).
- Key switching cannot bypass Google rate limits; key change never changes presenter voice/script/scenes/timeline.
