import os
import sys
import tempfile
from pathlib import Path

# Configure an isolated, deterministic runtime BEFORE importing the app.
_TMP = tempfile.mkdtemp(prefix="studio_test_")
os.environ["STUDIO_DATA_DIR"] = _TMP
os.environ["STUDIO_OFFLINE"] = "1"
os.environ["STUDIO_WORKER_AUTOSTART"] = "0"
os.environ["STUDIO_TTS_ENABLED"] = "0"
os.environ["STUDIO_RENDER_HEIGHT"] = "720"
os.environ["STUDIO_RENDER_PRESET"] = "ultrafast"
os.environ["STUDIO_RENDER_CRF"] = "30"
os.environ["STUDIO_SECRET_KEY"] = "unit-test-secret-key-not-for-production"
os.environ["STUDIO_DATABASE_URL"] = f"sqlite:///{Path(_TMP) / 'studio_test.db'}"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

# Ensure the database schema exists for tests that talk to app.db directly.
from app import db as _db  # noqa: E402

_db.init_db()


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        yield c
