"""P7 and P8: approve, reject, and a comment that remakes one shot only."""
import hashlib

import sql
from app.core.exceptions import NotRun
from app.integrations import fakes
from conftest import finished, start, until


def digest(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def clips(reel_id):
    return {s["position"]: digest(s["clip_path"]) for s in sql.rows("SELECT * FROM shots WHERE reel_id = ? ORDER BY version", reel_id)}


def reel_of(client, batch, i):
    return client.get(f"/api/batches/{batch['id']}").json()["reels"][i]


def test_comment_remakes_only_that_shot(a):
    batch = finished(a, start(a))
    reel = batch["reels"][1]
    before, calls = clips(reel["id"]), sql.one("SELECT MAX(id) FROM ai_calls")[0]
    r = a.post(f"/api/shots/{reel['shots'][0]['id']}/redo", json={"comment": "Slower, please"})
    assert r.status_code == 202 and r.json()["version"] == 2
    new = until(lambda: not (now := reel_of(a, batch, 1))["redoing"] and now)
    after = clips(reel["id"])
    assert after[1] != before[1] and (after[2], after[3]) == (before[2], before[3])
    assert new["video_url"] != reel["video_url"] and new["state"] == "ready"
    assert new["shots"][0]["comment"] == "Slower, please" and [c["version"] for c in new["shots"][0]["critic_results"]] == [1, 2]
    used = [r["purpose"] for r in sql.rows("SELECT purpose FROM ai_calls WHERE id > ?", calls)]
    assert sorted(used) == ["critic", "director_redo", "voice", "word_times"]


def test_a_failed_redo_keeps_the_old_reel_and_says_so(a, monkeypatch):
    batch = finished(a, start(a))
    reel = batch["reels"][0]

    def broken(*args):
        raise NotRun("429")

    monkeypatch.setattr(fakes.text, "ask", broken)
    a.post(f"/api/shots/{reel['shots'][0]['id']}/redo", json={"comment": "x"})
    new = until(lambda: not (now := reel_of(a, batch, 0))["redoing"] and now)
    assert new["video_url"] == reel["video_url"] and new["shots"][0]["state"] == "done"
    assert "The redo did not work (429)" in new["shots"][0]["note"]


def test_decisions(a):
    batch = finished(a, start(a))
    url = lambda i: f"/api/reels/{batch['reels'][i]['id']}/decision"
    assert a.post(url(0), json={"decision": "approved"}).json() == {"state": "approved"}
    assert a.post(url(0), json={"decision": "rejected"}).status_code == 409
    assert a.post(url(1), json={"decision": "rejected"}).json() == {"state": "rejected"}
    assert a.post(url(2), json={"decision": "maybe"}).status_code == 422
    assert a.post(f"/api/shots/{batch['reels'][0]['shots'][0]['id']}/redo", json={"comment": "x"}).status_code == 409
    assert a.post(f"/api/shots/{batch['reels'][2]['shots'][0]['id']}/redo", json={"comment": "   "}).status_code == 422


def test_player_can_seek_and_download(a):
    reel = finished(a, start(a))["reels"][0]
    part = a.get(reel["video_url"], headers={"Range": "bytes=4-9"})
    assert part.status_code == 206 and len(part.content) == 6
    assert "attachment" in (h := a.get(reel["download_url"]).headers["content-disposition"]) and "FAKE" in h
