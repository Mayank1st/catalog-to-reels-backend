"""Runs batches. Each step reads the database, does its part and saves, so a restart carries on from there.

planning -> directing -> budgeting -> making -> review
"""
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import agents, audio, catalog, config, db, providers, render
from .ledger import CallFailed, Limits, Scope, call, used_today

log = logging.getLogger("worker")
LOCAL = Limits("runs")


def start(target, *args) -> None:
    threading.Thread(target=target, args=args, daemon=True).start()


def resume() -> None:
    """Called once when the app starts."""
    db.run("UPDATE imports SET state = 'failed', finished_at = ?, errors = ? WHERE state = 'running'", db.now(),
           json.dumps([{"row": 0, "message": "The app restarted during this import. Import again."}]))
    for b in db.rows("SELECT id FROM batches WHERE state NOT IN ('review', 'failed')"):
        log.info("resuming batch %s", b["id"])
        start(run_batch, b["id"])
    for s in db.rows("SELECT s.id FROM shots s JOIN reels r ON r.id = s.reel_id WHERE r.redoing = 1 AND s.version > 1"
                     " AND s.id = (SELECT MAX(id) FROM shots WHERE reel_id = r.id)"):
        start(run_redo, s["id"])


# ---------- A batch ----------

def run_batch(batch_id: int) -> None:
    batch = db.one("SELECT * FROM batches WHERE id = ?", batch_id)
    try:
        _plan(batch)
        _direct(batch)
        _budget(batch)
        db.update("batches", batch_id, state="making")
        reels = db.rows("SELECT id FROM reels WHERE batch_id = ? AND state IN ('queued', 'making', 'assembling') ORDER BY rank", batch_id)
        with ThreadPoolExecutor(5) as pool:
            list(pool.map(lambda r: _make_reel(batch, r["id"]), reels))
        db.update("batches", batch_id, state="review", finished_at=db.now())
    except CallFailed as e:
        step = {"planning": "planner", "directing": "director", "budgeting": "budget agent"}[
            db.one("SELECT state FROM batches WHERE id = ?", batch_id)["state"]]
        db.update("batches", batch_id, state="failed", finished_at=db.now(), error=f"The {step} did not finish: {e}.")
    except Exception:
        log.exception("batch %s stopped", batch_id)
        db.update("batches", batch_id, state="failed", finished_at=db.now(), error="The app hit an unexpected error. The details are in its log.")


def _scope(batch, target: str, shot_id: int | None = None) -> Scope:
    return Scope(batch["brand_id"], batch["id"], target, batch["run"], shot_id)


def product_facts(p) -> dict:
    return {"title": p["title"], "description": p["description"][:600], "price": p["price"], "currency": p["currency"], "tags": p["tags"][:200]}


def _plan(batch) -> None:
    if not db.one("SELECT 1 FROM reels WHERE batch_id = ?", batch["id"]):
        db.update("batches", batch["id"], state="planning")
        products = db.rows("SELECT * FROM products WHERE brand_id = ? AND active = 1 AND available = 1 ORDER BY published_at DESC, id", batch["brand_id"])
        facts = [{"product_id": p["id"], **product_facts(p), "published_at": p["published_at"], "photo": p["photo_hash"],
                  "photo_size": p["photo_size"], "clean_cutout": not p["cutout_path"].endswith(".card.png")} for p in products]
        picks = agents.plan(batch["mode"], _scope(batch, "batch"), facts)
        with db.write() as con:
            con.executemany("INSERT INTO reels (brand_id, batch_id, product_id, rank, reason) VALUES (?, ?, ?, ?, ?)",
                            [(batch["brand_id"], batch["id"], p.product_id, p.rank, p.reason) for p in picks])


def _direct(batch) -> None:
    todo = db.rows("SELECT * FROM reels r WHERE batch_id = ? AND state = 'queued'"
                   " AND NOT EXISTS (SELECT 1 FROM shots WHERE reel_id = r.id)", batch["id"])
    if not todo:
        return
    db.update("batches", batch["id"], state="directing")

    def one(reel) -> str | None:
        product = db.one("SELECT * FROM products WHERE id = ?", reel["product_id"])
        try:
            shots = agents.direct(batch["mode"], _scope(batch, f"reel:{reel['id']}"), product_facts(product), Path(product["photo_path"]))
        except CallFailed as e:
            db.update("reels", reel["id"], state="needs_person", error=f"The director did not finish: {e}. No shots were written.")
            return str(e)
        with db.write() as con:
            con.executemany(
                "INSERT INTO shots (brand_id, reel_id, position, role, seconds, on_screen_text, voice_over, motion_prompt, cheap_motion)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(batch["brand_id"], reel["id"], i, s.role, s.seconds, s.on_screen_text, s.voice_over, s.motion_prompt, s.cheap_motion)
                 for i, s in enumerate(shots, 1)])

    with ThreadPoolExecutor(5) as pool:
        errors = list(pool.map(one, todo))
    if not db.one("SELECT 1 FROM shots s JOIN reels r ON r.id = s.reel_id WHERE r.batch_id = ?", batch["id"]):
        raise CallFailed(errors[0])


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _budget(batch) -> None:
    """The agent scores and asks. This code spends: best score first, until a limit is reached."""
    shots = db.rows("SELECT s.*, r.rank, p.title, p.description, p.tags FROM shots s JOIN reels r ON r.id = s.reel_id"
                    " JOIN products p ON p.id = r.product_id WHERE r.batch_id = ? AND s.version = 1 ORDER BY r.rank, s.position", batch["id"])
    if all(s["decision"] for s in shots):
        return
    db.update("batches", batch["id"], state="budgeting")
    video = providers.video(batch["mode"])
    with db.connect() as con:
        left = video.limits.per_day - used_today(con, video.model)
    facts = [{"shot_id": s["id"], "product_rank": s["rank"], "product": s["title"], "description": s["description"][:200], "tags": s["tags"][:200],
              "role": s["role"], "on_screen_text": s["on_screen_text"], "motion_prompt": s["motion_prompt"], "cheap_motion": s["cheap_motion"]} for s in shots]
    decisions = agents.budget(batch["mode"], _scope(batch, "batch"), facts, left)
    order = {s["id"]: i for i, s in enumerate(shots)}
    asked = sorted((d for d in decisions if d.want == "video"), key=lambda d: (d.drift_risk - d.motion_value, order[d.shot_id]))
    limit = min(config.VIDEO_SHOTS_PER_BATCH, int(left // config.CLIP_UNITS))
    with db.write() as con:
        for d in decisions:
            decision, reason = "cheap", d.reason
            if d.want == "video":
                place = asked.index(d) + 1
                if d.motion_value <= d.drift_risk:
                    reason = f"Asked for video, but the risk of changing the product is not worth it. {d.reason}"
                elif place <= limit:
                    decision, reason = "video", f"Ranked {_ordinal(place)} of {len(asked)} that asked for video. {d.reason}"
                elif limit < config.VIDEO_SHOTS_PER_BATCH:
                    reason = f"Ranked {_ordinal(place)}, but today's free video clips left: {limit}. {d.reason}"
                else:
                    reason = f"Ranked {_ordinal(place)}; the limit is {limit} video shots. {d.reason}"
            con.execute("UPDATE shots SET motion_value = ?, drift_risk = ?, want = ?, decision = ?, decision_reason = ? WHERE id = ?",
                        (d.motion_value, d.drift_risk, d.want, decision, reason, d.shot_id))


# ---------- A reel ----------

LATEST = "SELECT * FROM shots s WHERE reel_id = ? AND version = (SELECT MAX(version) FROM shots WHERE reel_id = s.reel_id AND position = s.position) ORDER BY position"


def _stage(product, shot) -> render.Stage:
    """The product on its set. A cheap clip made again uses the photo card: only the cut-out can have been wrong."""
    again = shot["decision"] == "cheap" and shot["clip_no"] > 1
    look = db.one("SELECT rank FROM reels WHERE id = ?", shot["reel_id"])["rank"]
    return render.Stage(catalog.card(Path(product["photo_path"])) if again else Path(product["cutout_path"]), shot["role"], look)


def _make_reel(batch, reel_id: int) -> None:
    db.update("reels", reel_id, state="making")
    reel = db.one("SELECT * FROM reels WHERE id = ?", reel_id)
    try:
        product = db.one("SELECT * FROM products WHERE id = ?", reel["product_id"])
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda s: _make_shot(batch, product, s["id"]), db.rows(LATEST, reel_id)))
        db.update("reels", reel_id, state="assembling")
        _assemble(batch, reel, product)
    except Exception as e:
        log.exception("reel %s stopped", reel_id)
        db.run("UPDATE shots SET state = 'needs_person' WHERE reel_id = ? AND state != 'done'", reel_id)
        db.update("reels", reel_id, state="needs_person", error=f"This reel was not put together: {e}")


def _assemble(batch, reel, product) -> None:
    """Join the three latest clips. Also done when a shot needs a person, so there is something to watch."""
    shots = db.rows(LATEST, reel["id"])
    version = reel["file_version"] + 1
    out = config.DATA / "reels" / str(reel["id"]) / f"v{version}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    label = lambda s: None if batch["mode"] == "live" else "FAKE CLIP, NOT AI VIDEO" if s["decision"] == "video" else "FAKE AI MODE"
    render.assemble([{**dict(s), "stage": _stage(product, s), "clip": s["clip_path"], "voice": s["voice_path"], "words": json.loads(s["words"]), "label": label(s)} for s in shots],
                    agents.money(product), audio.music_bed(), out)
    person = any(s["state"] == "needs_person" for s in shots)
    db.update("reels", reel["id"], file_path=str(out), file_version=version, redoing=0, error=None,
              state="needs_person" if person else "ready")


# ---------- A shot ----------

def _make_shot(batch, product, shot_id: int) -> None:
    """Voice, clip, critic. A clip that changed the product is made once more; after that a person decides."""
    _voice(batch, shot_id)
    while True:
        shot = db.one("SELECT * FROM shots WHERE id = ?", shot_id)
        if shot["state"] in ("done", "needs_person"):
            return
        if not shot["clip_path"]:
            db.update("shots", shot_id, state="rendering")
            _make_clip(batch, product, shot)
        db.update("shots", shot_id, state="checking")
        _check_clip(batch, product, db.one("SELECT * FROM shots WHERE id = ?", shot_id))


def _voice(batch, shot_id: int) -> None:
    shot = db.one("SELECT * FROM shots WHERE id = ?", shot_id)
    if shot["voice_path"]:
        return
    path = _folder(shot_id) / "voice.wav"
    scope = _scope(batch, f"shot:{shot_id}", shot_id)
    length = call(scope, "voice", "local", "kokoro-v1.0", 1, LOCAL, lambda job: ({"seconds": audio.speak(shot["voice_over"], path)}, None))["seconds"]
    words = call(scope, "word_times", "local", "whisper-base.en", 1, LOCAL, lambda job: ({"words": audio.time_words(shot["voice_over"], path)}, None))["words"]
    seconds = round(min(5, max(shot["seconds"], length + render.VOICE_AT + 0.3)) * render.FPS) / render.FPS  # whole frames
    db.update("shots", shot_id, voice_path=str(path), words=json.dumps(words), seconds=seconds)


def _folder(shot_id: int) -> Path:
    folder = config.DATA / "shots" / str(shot_id)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _retry_note(shot_id: int, who: str):
    def on_retry(attempt: int, at: str | None, error: str | None) -> None:
        db.update("shots", shot_id, attempt=attempt, retry_at=at, note=f"{who}: {error}" if error else None)
    return on_retry


def _make_clip(batch, product, shot) -> None:
    out = _folder(shot["id"]) / f"clip{shot['clip_no']}-{shot['decision']}.mp4"
    if shot["decision"] == "video":
        try:
            _video_clip(batch, product, shot, out)
        except CallFailed as e:
            note = f"No video clip ({e}). Using cheap motion."
            db.update("shots", shot["id"], decision="cheap", note=note, attempt=1, retry_at=None,
                      decision_reason=f"{shot['decision_reason']} {note}")
            return _make_clip(batch, product, db.one("SELECT * FROM shots WHERE id = ?", shot["id"]))
    elif not out.exists():
        render.cheap_clip(_stage(product, shot), shot["cheap_motion"], shot["seconds"], out)
    db.update("shots", shot["id"], clip_path=str(out), attempt=1, retry_at=None)


def _promised(batch_id: int):
    """Units for shots of this batch that were granted video and have not booked it yet. A redo must not take them."""
    return lambda con: config.CLIP_UNITS * con.execute(
        "SELECT COUNT(*) FROM shots s JOIN reels r ON r.id = s.reel_id WHERE r.batch_id = ? AND s.version = 1 AND s.clip_no = 1"
        " AND s.decision = 'video' AND s.clip_path IS NULL"
        " AND NOT EXISTS (SELECT 1 FROM ai_calls WHERE shot_id = s.id AND purpose = 'video' AND units > 0)", (batch_id,)).fetchone()[0]


def _video_clip(batch, product, shot, out: Path) -> None:
    video = providers.video(batch["mode"])
    redo = shot["clip_no"] > 1 or shot["version"] > 1
    clips = config.VIDEO_REDOS_PER_BATCH if redo else config.VIDEO_SHOTS_PER_BATCH
    still = _folder(shot["id"]) / "still.jpg"
    render.video_still(_stage(product, shot), still)
    seed = shot["id"] * 1000 + shot["clip_no"]

    def make(job):
        video.generate(still, shot["motion_prompt"], seed, out, job)
        return {"file": out.name, "seconds": render.probe(out)}, None

    with video.turn:  # wait first, book second: a crash can only touch the one clip being sent
        call(_scope(batch, f"shot:{shot['id']}:clip{shot['clip_no']}", shot["id"]), "video_redo" if redo else "video", video.provider, video.model,
             config.CLIP_UNITS, video.limits, make, batch_cap=clips * config.CLIP_UNITS, scarce=True,
             **({"leave": _promised(batch["id"])} if redo else {}), on_retry=_retry_note(shot["id"], "Video provider"))


def _check_clip(batch, product, shot) -> None:
    n = shot["clip_no"]
    frames = render.critic_frames(Path(shot["clip_path"]), _folder(shot["id"]) / f"frames{n}")
    try:
        v = agents.criticise(batch["mode"], _scope(batch, f"shot:{shot['id']}:clip{n}", shot["id"]), product["title"], shot["decision"], shot["role"],
                             Path(product["photo_path"]), frames, on_retry=_retry_note(shot["id"], "Critic"))
        result = v.model_dump()
    except CallFailed as e:  # an unchecked clip never passes
        v, result = None, {"verdict": None, "shape_ok": None, "colour_ok": None, "logo_text_ok": None, "added_objects": [],
                           "issue": f"The critic did not answer ({e}). This clip has not been checked."}
    if v and v.passed:
        after = dict(state="done", note=shot["note"] if n == 1 else "The critic failed the first clip and passed this one.")
    elif v and n == 1:
        after = dict(state="rendering", clip_no=2, clip_path=None, note="Redoing once: the critic did not pass the first clip.")
    else:
        after = dict(state="needs_person", note="The critic did not pass this clip twice." if v else "The critic could not check this clip.")
    with db.write() as con:  # the verdict and what follows from it are saved together
        con.execute("INSERT OR IGNORE INTO critic_results (brand_id, shot_id, attempt, clip_kind, verdict, shape_ok, colour_ok, logo_text_ok,"
                    " added_objects, issue, frames, checked_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (batch["brand_id"], shot["id"], n, shot["decision"], result["verdict"], result["shape_ok"], result["colour_ok"],
                     result["logo_text_ok"], json.dumps(result["added_objects"]), result["issue"], json.dumps([str(f) for f in frames]), db.now()))
        after |= dict(attempt=1, retry_at=None)
        con.execute(f"UPDATE shots SET {', '.join(k + ' = ?' for k in after)} WHERE id = ?", (*after.values(), shot["id"]))


# ---------- Redo of one shot ----------

def run_redo(shot_id: int) -> None:
    """Make one new version of one shot, then join it with the other two clips, which are not touched."""
    shot = db.one("SELECT * FROM shots WHERE id = ?", shot_id)
    reel = db.one("SELECT * FROM reels WHERE id = ?", shot["reel_id"])
    batch = db.one("SELECT * FROM batches WHERE id = ?", reel["batch_id"])
    old = db.one("SELECT * FROM shots WHERE reel_id = ? AND position = ? AND version = ?", reel["id"], shot["position"], shot["version"] - 1)
    try:
        product = db.one("SELECT * FROM products WHERE id = ?", reel["product_id"])
        plan = {k: old[k] for k in ("role", "on_screen_text", "voice_over", "motion_prompt", "cheap_motion", "seconds")}
        new = agents.redirect(batch["mode"], _scope(batch, f"shot:{shot_id}", shot_id), product_facts(product), Path(product["photo_path"]), plan,
                              shot["comment"], on_retry=_retry_note(shot_id, "Director"))
        if not shot["voice_path"]:  # after a restart, keep what was already made
            db.update("shots", shot_id, **new.model_dump())
        _make_shot(batch, product, shot_id)
        _assemble(batch, reel, product)
    except Exception as e:
        log.exception("redo of shot %s stopped", shot_id)
        kept = {k: old[k] for k in ("seconds", "on_screen_text", "voice_over", "motion_prompt", "cheap_motion", "decision", "decision_reason",
                                    "state", "clip_path", "voice_path", "words")}
        db.update("shots", shot_id, **kept, attempt=1, retry_at=None, note=f"The redo did not work ({e}). The earlier clip was kept.")
        db.update("reels", reel["id"], redoing=0)
