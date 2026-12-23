"""R7: every AI call is logged with model, units, time and cost, and no key is in the project."""
import re
import subprocess

import sql
from app.core.exceptions import BadResponse
from app.integrations import fakes
from conftest import ROOT, finished, provider_calls, start

KEY = re.compile(r"AIza[0-9A-Za-z_-]{30,}|AQ\.[0-9A-Za-z_-]{30,}|hf_[0-9A-Za-z]{30,}|sk-[0-9A-Za-z_-]{20,}")


def test_calls_made_equal_calls_logged_including_failures(a, monkeypatch):
    ask, fails = fakes.text.ask, [1, 1]

    def flaky(*args):
        reply = ask(*args)  # the call happened, then the answer was bad
        if fails:
            fails.pop()
            raise BadResponse("cut off")
        return reply

    monkeypatch.setattr(fakes.text, "ask", flaky)
    finished(a, start(a))
    rows = sql.rows("SELECT * FROM ai_calls")
    outside = [r for r in rows if r["provider"] != "local"]
    assert len(outside) == len(provider_calls()) == 22 + 2 + 3  # text, two failed attempts, video
    assert sum(r["state"] == "failed" for r in rows) == 2
    assert sum(r["provider"] == "local" for r in rows) == 30  # voice and word times for 15 shots
    for r in rows:
        assert r["model"] and r["unit"] and r["units"] > 0 and r["started_at"] <= r["ended_at"] and r["cost_usd"] == 0
        assert r["result"] or r["error"]


def test_no_key_in_files_or_history():
    skip = {".venv", "data", "models", ".git"}  # at the top only: app/models is code
    for path in ROOT.rglob("*"):
        if path.is_file() and path.relative_to(ROOT).parts[0] not in skip and path.name != ".env" and path.stat().st_size < 2_000_000:
            assert not KEY.search(path.read_text(errors="ignore")), path
    assert ".env" in (ROOT / ".gitignore").read_text().split()
    if (ROOT / ".git").exists():
        log = subprocess.run(["git", "-C", str(ROOT), "log", "-p", "--all"], capture_output=True, text=True, errors="ignore").stdout
        assert not KEY.search(log)
