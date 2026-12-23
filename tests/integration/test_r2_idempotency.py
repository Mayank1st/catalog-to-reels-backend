"""Rule 2: sending the same batch again makes no second batch, job or AI call."""
from concurrent.futures import ThreadPoolExecutor

import sql
from app.models import Batch
from app.services import progress
from app.workers import batch as batch_worker
from conftest import finished, provider_calls, start


def count(table: str) -> int:
    return sql.one(f"SELECT COUNT(*) FROM {table}")[0]


def test_same_form_sent_many_times(a):
    token = a.get("/api/run-token").json()["run_token"]

    def send_form(_):
        return a.post("/api/batches", json={"run_token": token})

    # Eight times at the same moment: one creates the batch, seven get the same one back
    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(send_form, range(8)))
    status_codes = sorted(reply.status_code for reply in replies)
    assert status_codes == [200, 200, 200, 200, 200, 200, 200, 201]
    batch_ids = {reply.json()["batch_id"] for reply in replies}
    assert len(batch_ids) == 1

    batch_id = batch_ids.pop()
    finished(a, batch_id)
    calls_before = len(provider_calls())
    assert count("batches") == 1
    assert count("reels") == 5
    assert count("shots") == 15

    # Once more, after the batch has finished
    assert send_form(None).json() == {"batch_id": batch_id, "created": False}
    assert len(provider_calls()) == calls_before
    assert count("batches") == 1


def test_running_the_same_batch_again_reuses_every_result(a):
    batch_id = start(a)
    finished(a, batch_id)
    calls_before = len(provider_calls())
    rows_before = count("ai_calls")

    batch_worker.run_batch(1, int(batch_id))

    assert len(provider_calls()) == calls_before
    assert count("ai_calls") == rows_before
    assert count("reels") == 5


def test_an_answer_saved_just_before_a_crash_is_not_asked_for_again(a):
    """The app dies after the planner's answer is saved, and before the picks are."""
    batch_id = start(a)
    finished(a, batch_id)
    calls_before = len(provider_calls())
    for table in ("critic_results", "shots", "reels"):
        sql.run(f"DELETE FROM {table}")

    batch = progress.get_row(Batch, 1, int(batch_id))
    batch_worker.plan_reels(batch)

    assert count("reels") == 5
    assert len(provider_calls()) == calls_before


def test_a_fresh_form_starts_a_new_batch(a):
    finished(a, start(a))
    calls_of_one_batch = len(provider_calls())
    finished(a, start(a))
    assert count("batches") == 2
    assert len(provider_calls()) == 2 * calls_of_one_batch


def test_double_click_on_redo_makes_one_redo(a):
    batch = finished(a, start(a))
    shot = batch["reels"][0]["shots"][0]

    def send_redo(_):
        reply = a.post(f"/api/shots/{shot['id']}/redo", json={"comment": "slower"})
        return reply.status_code

    with ThreadPoolExecutor(4) as pool:
        status_codes = sorted(pool.map(send_redo, range(4)))
    assert status_codes == [202, 409, 409, 409]
    assert sql.one("SELECT COUNT(*) FROM shots WHERE version = 2")[0] == 1
