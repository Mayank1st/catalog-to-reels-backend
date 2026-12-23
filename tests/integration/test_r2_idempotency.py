"""R2: sending the same batch again makes no second batch, job or AI call."""
from concurrent.futures import ThreadPoolExecutor

import sql
from app.models import Batch
from app.services import progress
from app.workers import batch
from conftest import finished, provider_calls, start


def count(table):
    return sql.one(f"SELECT COUNT(*) FROM {table}")[0]


def test_same_form_sent_many_times(a):
    token = a.get("/api/run-token").json()["run_token"]
    send = lambda _: a.post("/api/batches", json={"run_token": token})
    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(send, range(8)))
    assert sorted(r.status_code for r in replies) == [200] * 7 + [201]
    batch_id = replies[0].json()["batch_id"]
    assert {r.json()["batch_id"] for r in replies} == {batch_id}
    finished(a, batch_id)
    calls = len(provider_calls())
    assert (count("batches"), count("reels"), count("shots")) == (1, 5, 15)

    assert send(0).json() == {"batch_id": batch_id, "created": False}  # and again after it finished
    assert len(provider_calls()) == calls and count("batches") == 1


def test_running_the_same_batch_again_reuses_every_result(a):
    batch_id = start(a)
    finished(a, batch_id)
    calls, logged = len(provider_calls()), count("ai_calls")
    batch.run_batch(1, int(batch_id))
    assert (len(provider_calls()), count("ai_calls"), count("reels")) == (calls, logged, 5)


def test_an_answer_saved_just_before_a_crash_is_not_asked_for_again(a):
    """The app dies after the planner's answer is saved and before the picks are."""
    batch_id = start(a)
    finished(a, batch_id)
    calls = len(provider_calls())
    for table in ("critic_results", "shots", "reels"):
        sql.run(f"DELETE FROM {table}")
    batch.plan(progress.get(Batch, 1, int(batch_id)))
    assert count("reels") == 5 and len(provider_calls()) == calls


def test_a_fresh_form_starts_a_new_batch(a):
    finished(a, start(a))
    calls = len(provider_calls())
    finished(a, start(a))
    assert count("batches") == 2 and len(provider_calls()) == 2 * calls


def test_double_click_on_redo_makes_one_redo(a):
    shot = finished(a, start(a))["reels"][0]["shots"][0]
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda _: a.post(f"/api/shots/{shot['id']}/redo", json={"comment": "slower"}).status_code, range(4)))
    assert sorted(codes) == [202, 409, 409, 409]
    assert sql.one("SELECT COUNT(*) FROM shots WHERE version = 2")[0] == 1
