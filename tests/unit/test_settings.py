"""The tests, and every process a test starts, stay in fake mode whatever .env says."""
import os
import shutil
import subprocess
import sys

from conftest import ROOT


def test_no_env_file_can_make_a_test_live(tmp_path):
    (tmp_path / "app" / "core").mkdir(parents=True)
    shutil.copy(ROOT / "app" / "core" / "config.py", tmp_path / "app" / "core")
    (tmp_path / ".env").write_text("AI_MODE=live\nGROQ_API_KEY=k\nHF_TOKEN=k\nVIDEO_UNITS_PER_DAY=1\n")
    show = "from app.core.config import settings as s; print(s.ai_mode, s.groq_api_key + s.hf_token, s.video_units_per_day)"
    read = lambda env: subprocess.run([sys.executable, "-c", show], cwd=tmp_path, env=env, capture_output=True, text=True).stdout.split()
    assert read({}) == ["live", "kk", "1"]  # the file is really read
    assert read(dict(os.environ)) == ["fake", "270"]  # what every test, and every process a test starts, gets
