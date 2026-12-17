# AI Video Production Studio

Bengali-first, chat-first AI video production studio. Backend: FastAPI + SQLite/PostgreSQL. Frontend: React + Vite + TypeScript PWA.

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