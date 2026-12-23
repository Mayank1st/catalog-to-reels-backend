"""Rule 7: every AI call is logged with model, units, time and cost, and no key is in the project."""
import re
import subprocess

import sql
from app.core.exceptions import BadResponse
from app.integrations import fakes
from conftest import ROOT, finished, provider_calls, start

# What keys of Google, Hugging Face and OpenAI-like services look like
KEY = re.compile(
    r"AIza[0-9A-Za-z_-]{30,}"
    r"|AQ\.[0-9A-Za-z_-]{30,}"
    r"|hf_[0-9A-Za-z]{30,}"
    r"|gsk_[0-9A-Za-z]{30,}"
    r"|sk-[0-9A-Za-z_-]{20,}"
)
NOT_OURS = {".venv", "data", "models", ".git"}  # only at the top; app/models is code


def test_calls_made_equal_calls_logged_including_failures(a, monkeypatch):
    real_ask = fakes.text.ask
    failures_left = 2

    def first_two_answers_are_bad(*args):
        nonlocal failures_left
        reply = real_ask(*args)  # the call happened, then the answer was bad
        if failures_left > 0:
            failures_left -= 1
            raise BadResponse("cut off")
        return reply

    monkeypatch.setattr(fakes.text, "ask", first_two_answers_are_bad)
    finished(a, start(a))

    rows = sql.rows("SELECT * FROM ai_calls")
    local_rows = [row for row in rows if row["provider"] == "local"]
    outside_rows = [row for row in rows if row["provider"] != "local"]
    failed_rows = [row for row in rows if row["state"] == "failed"]
    assert len(outside_rows) == len(provider_calls())
    assert len(outside_rows) == 22 + 2 + 3  # text calls, the two failed ones, video clips
    assert len(local_rows) == 30  # voice and word times for 15 shots
    assert len(failed_rows) == 2

    for row in rows:
        assert row["model"]
        assert row["unit"]
        assert row["units"] > 0
        assert row["started_at"] <= row["ended_at"]
        assert row["cost_usd"] == 0
        assert row["result"] or row["error"]


def test_no_key_in_files_or_history():
    for path in ROOT.rglob("*"):
        top_folder = path.relative_to(ROOT).parts[0]
        if top_folder in NOT_OURS or path.name == ".env" or not path.is_file():
            continue
        if path.stat().st_size < 2_000_000:  # larger files are videos
            assert not KEY.search(path.read_text(errors="ignore")), path

    assert ".env" in (ROOT / ".gitignore").read_text().split()

    if (ROOT / ".git").exists():
        command = ["git", "-C", str(ROOT), "log", "-p", "--all"]
        result = subprocess.run(command, capture_output=True, text=True, errors="ignore")
        assert not KEY.search(result.stdout)
