"""The real app with quick media, for test_r4_resume to start and kill."""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
import fast_media  # noqa: E402
import uvicorn  # noqa: E402
from app.integrations import fakes  # noqa: E402
from app.main import app  # noqa: E402

fast_media.install()
fakes.text.drift_once = False
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
