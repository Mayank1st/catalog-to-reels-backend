"""The API. The frontend repo describes these replies in its lib/types.ts. The brand always comes from the login, never from the request."""
import json
import logging
import secrets
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from itertools import accumulate
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from itsdangerous import BadSignature, URLSafeSerializer
from pydantic import BaseModel, Field, StringConstraints
from starlette.middleware.sessions import SessionMiddleware

from . import catalog, config, db, providers, worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("api")


def _secret() -> str:
    """Signs the session cookie. Made on first start and kept in data/, out of git."""
    config.DATA.mkdir(parents=True, exist_ok=True)
    path = config.DATA / "session.key"
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(secrets.token_hex(32))
    return path.read_text()


SECRET = _secret()
run_tokens = URLSafeSerializer(SECRET, salt="run-token")


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    log.info("AI mode: %s", "LIVE" if config.MODE == "live" else "FAKE. No AI service is called and no clip or verdict is real")
    worker.resume()
    yield


app = FastAPI(title="Catalog to Reels", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=SECRET, same_site="lax", max_age=7 * 86400)


@app.middleware("http")
async def no_store(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-store")
    return response


def current_user(request: Request) -> sqlite3.Row:
    user = db.one("SELECT u.id, u.username, u.brand_id, b.name AS brand_name FROM users u JOIN brands b ON b.id = u.brand_id WHERE u.id = ?",
                  request.session.get("user_id"))
    if not user:
        raise HTTPException(401, "Log in first")
    return user


def current_brand(user: Annotated[sqlite3.Row, Depends(current_user)]) -> int:
    return user["brand_id"]


Brand = Annotated[int, Depends(current_brand)]


def mine(table: str, row_id: int, brand: int) -> sqlite3.Row:
    """A row of this brand, or 404. `table` comes from our own code."""
    row = db.one(f"SELECT * FROM {table} WHERE id = ? AND brand_id = ?", row_id, brand)
    if not row:
        raise HTTPException(404, "Not found")
    return row


# ---------- Login ----------

class Credentials(BaseModel):
    username: str
    password: str


def _me(user) -> dict:
    return {"username": user["username"], "brand_name": user["brand_name"], "mode": config.MODE}


@app.post("/api/login")
def login(body: Credentials, request: Request):
    user = db.one("SELECT u.*, b.name AS brand_name FROM users u JOIN brands b ON b.id = u.brand_id WHERE username = ?", body.username.strip().lower())
    if not user or not db.password_ok(body.password, user["password_hash"]):
        raise HTTPException(401, "Wrong username or password")
    request.session["user_id"] = user["id"]
    return _me(user)


@app.post("/api/logout", status_code=204)
def logout(request: Request):
    request.session.clear()


@app.get("/api/me")
def me(user: Annotated[sqlite3.Row, Depends(current_user)]):
    return _me(user)


# ---------- Catalog ----------

def _product(p) -> dict:
    return {"id": str(p["id"]), "title": p["title"], "price": p["price"], "currency": p["currency"], "available_for_sale": bool(p["available"]),
            "published_at": p["published_at"], "photo_url": f"/api/products/{p['id']}/photo?v={p['photo_hash']}",
            "cutout_url": f"/api/products/{p['id']}/cutout?v={p['photo_hash']}" if p["cutout_path"] else None}


@app.get("/api/catalog")
def get_catalog(brand: Brand):
    job = db.one("SELECT * FROM imports WHERE brand_id = ?", brand)
    running = job and job["state"] == "running"
    products = db.rows(f"SELECT * FROM products WHERE brand_id = ? AND {'import_id = ?' if running else 'active = ?'} ORDER BY id",
                       brand, job["id"] if running else 1)
    return {"products": [_product(p) for p in products],
            "import": job and {"source": job["source"], "state": job["state"], "done": job["done"], "total": job["total"],
                               "errors": json.loads(job["errors"]), "finished_at": job["finished_at"]}}


def _import(brand: int, source: str, load) -> dict:
    if db.one("SELECT 1 FROM batches WHERE brand_id = ? AND state NOT IN ('review', 'failed')", brand):
        raise HTTPException(409, "A batch is using this catalog. Import when it finishes.")
    if not catalog.begin(brand, source, load):
        raise HTTPException(409, "An import is already running")
    return {"state": "running"}


@app.post("/api/catalog/import/mock-shop", status_code=202)
def import_mock_shop(brand: Brand):
    return _import(brand, "mock.shop", catalog.from_mock_shop)


@app.post("/api/catalog/import/csv", status_code=202)
def import_csv(brand: Brand, file: UploadFile):
    data = file.file.read(2_000_001)
    if len(data) > 2_000_000:
        raise HTTPException(422, "The file is larger than 2 MB")
    try:
        parsed = catalog.parse_csv(data)
    except catalog.BadCsv as e:
        raise HTTPException(422, str(e)) from e
    return _import(brand, (file.filename or "catalog.csv")[:80], lambda: parsed)


# ---------- Batches ----------

@app.get("/api/run-token")
def run_token(brand: Brand):
    return {"run_token": run_tokens.dumps([brand, secrets.token_urlsafe(12)])}


class Start(BaseModel):
    run_token: str


@app.post("/api/batches", status_code=201)
def start_batch(body: Start, brand: Brand, response: Response):
    """The same form always leads to the same batch, however often or fast it is sent."""
    try:
        if run_tokens.loads(body.run_token)[0] != brand:
            raise BadSignature("other brand")
    except BadSignature as e:
        raise HTTPException(422, "Open the start form again") from e
    with db.write() as con:
        old = con.execute("SELECT id FROM batches WHERE brand_id = ? AND idem_key = ?", (brand, body.run_token)).fetchone()
        if old:
            response.status_code = 200
            return {"batch_id": str(old["id"]), "created": False}
        if con.execute("SELECT 1 FROM batches WHERE brand_id = ? AND state NOT IN ('review', 'failed')", (brand,)).fetchone():
            raise HTTPException(409, "A batch is already running")
        if con.execute("SELECT 1 FROM imports WHERE brand_id = ? AND state = 'running'", (brand,)).fetchone():
            raise HTTPException(409, "Wait for the import to finish")
        photos = con.execute("SELECT COUNT(DISTINCT photo_hash) FROM products WHERE brand_id = ? AND active = 1 AND available = 1", (brand,)).fetchone()[0]
        if photos < 5:
            raise HTTPException(422, "A batch needs at least 5 available products with different photos")
        batch_id = con.execute("INSERT INTO batches (brand_id, idem_key, mode, state, started_at) VALUES (?, ?, ?, 'planning', ?)",
                               (brand, body.run_token, config.MODE, db.now())).lastrowid
    worker.start(worker.run_batch, batch_id)
    return {"batch_id": str(batch_id), "created": True}


@app.post("/api/batches/{batch_id}/retry", status_code=202)
def retry_batch(batch_id: int, brand: Brand):
    mine("batches", batch_id, brand)
    with db.write() as con:
        try:
            changed = con.execute("UPDATE batches SET state = 'planning', run = run + 1, error = NULL, finished_at = NULL"
                                  " WHERE id = ? AND brand_id = ? AND state = 'failed'", (batch_id, brand)).rowcount
        except sqlite3.IntegrityError as e:
            raise HTTPException(409, "A batch is already running") from e
        if not changed:
            raise HTTPException(409, "Only a failed batch can be retried")
        con.execute("UPDATE reels SET state = 'queued', error = NULL WHERE batch_id = ? AND file_path IS NULL", (batch_id,))
    worker.start(worker.run_batch, batch_id)
    return {"state": "planning"}


def _critic(c) -> dict:
    flag = lambda v: None if v is None else bool(v)
    return {"id": str(c["id"]), "version": c["version"], "attempt": c["attempt"], "clip_kind": c["clip_kind"], "verdict": c["verdict"],
            "shape_ok": flag(c["shape_ok"]), "colour_ok": flag(c["colour_ok"]), "logo_text_ok": flag(c["logo_text_ok"]),
            "added_objects": json.loads(c["added_objects"]), "issue": c["issue"], "checked_at": c["checked_at"],
            "frame_urls": [f"/api/critic-results/{c['id']}/frames/{n}" for n in range(1, 6)]}


SHOT_FIELDS = ("position", "version", "role", "seconds", "on_screen_text", "voice_over", "cheap_motion", "motion_value", "drift_risk", "want",
               "decision", "decision_reason", "state", "attempt", "retry_at", "note", "comment")


@app.get("/api/batches/{batch_id}")
def get_batch(batch_id: str, brand: Brand):
    if batch_id != "latest" and not batch_id.isdecimal():
        raise HTTPException(404, "Not found")
    batch = (db.one("SELECT * FROM batches WHERE brand_id = ? ORDER BY id DESC LIMIT 1", brand) if batch_id == "latest"
             else mine("batches", int(batch_id), brand))
    if not batch:
        raise HTTPException(404, "No batch yet")
    reels = db.rows("SELECT * FROM reels WHERE batch_id = ? ORDER BY rank", batch["id"])
    products = {p["id"]: p for p in db.rows("SELECT p.* FROM products p JOIN reels r ON r.product_id = p.id WHERE r.batch_id = ?", batch["id"])}
    shots = db.rows("SELECT s.* FROM shots s JOIN reels r ON r.id = s.reel_id WHERE r.batch_id = ? ORDER BY s.version", batch["id"])
    checks = db.rows("SELECT c.*, s.reel_id, s.position, s.version FROM critic_results c JOIN shots s ON s.id = c.shot_id"
                     " JOIN reels r ON r.id = s.reel_id WHERE r.batch_id = ? ORDER BY c.id", batch["id"])

    def reel(r) -> dict:
        latest = [s for _, s in sorted({s["position"]: s for s in shots if s["reel_id"] == r["id"]}.items())]
        starts = accumulate((s["seconds"] for s in latest), initial=0)
        url = f"/api/reels/{r['id']}/video?v={r['file_version']}" if r["file_path"] else None
        return {"id": str(r["id"]), "rank": r["rank"], "reason": r["reason"], "state": r["state"], "error": r["error"],
                "product": _product(products[r["product_id"]]), "redoing": bool(r["redoing"]), "video_url": url,
                "download_url": url and url + "&download=1",
                "shots": [{"id": str(s["id"]), **{k: s[k] for k in SHOT_FIELDS}, "max_attempts": config.MAX_ATTEMPTS, "start_seconds": round(at, 3),
                           "critic_results": [_critic(c) for c in checks if (c["reel_id"], c["position"]) == (r["id"], s["position"])]}
                          for s, at in zip(latest, starts)]}

    return {"id": str(batch["id"]), "mode": batch["mode"], "state": batch["state"], "error": batch["error"], "started_at": batch["started_at"],
            "finished_at": batch["finished_at"], "reels": [reel(r) for r in reels]}


@app.get("/api/quota")
def quota(brand: Brand):
    since = db.stamp(datetime.now(timezone.utc) - timedelta(hours=24))
    out = []
    for p, clip in ((providers.video(config.MODE), config.CLIP_UNITS), (providers.text(config.MODE, vision=True), None)):
        row = db.one("SELECT COALESCE(SUM(units), 0) AS booked, COALESCE(SUM(CASE WHEN state IN ('reserved', 'submitted') THEN units END), 0) AS reserved,"
                     " MIN(CASE WHEN units > 0 THEN started_at END) AS oldest FROM ai_calls WHERE model = ? AND started_at > ?", p.model, since)
        left = max(0, p.limits.per_day - row["booked"])
        out.append({"provider": p.provider, "label": p.label, "unit": p.limits.unit, "limit": p.limits.per_day, "used": row["booked"] - row["reserved"],
                    "reserved": row["reserved"], "left": left, "clips_left": int(left // clip) if clip else None,
                    "resets_at": row["oldest"] and db.stamp(datetime.fromisoformat(row["oldest"]) + timedelta(hours=24))})
    return {"providers": out}


# ---------- Review ----------

class Choice(BaseModel):
    decision: Literal["approved", "rejected"]


@app.post("/api/reels/{reel_id}/decision")
def decide(reel_id: int, body: Choice, brand: Brand):
    reel = mine("reels", reel_id, brand)
    if body.decision == "approved" and not reel["file_path"]:
        raise HTTPException(409, "There is no reel file to approve")
    if not db.run("UPDATE reels SET state = ? WHERE id = ? AND brand_id = ? AND state IN ('ready', 'needs_person') AND redoing = 0",
                  body.decision, reel_id, brand):
        raise HTTPException(409, "This reel was already decided, or is still being made")
    return {"state": body.decision}


class Comment(BaseModel):
    comment: Annotated[str, StringConstraints(strip_whitespace=True), Field(min_length=1, max_length=300)]


@app.post("/api/shots/{shot_id}/redo", status_code=202)
def redo_shot(shot_id: int, body: Comment, brand: Brand):
    shot = mine("shots", shot_id, brand)
    with db.write() as con:
        if con.execute("SELECT 1 FROM shots WHERE reel_id = ? AND position = ? AND version > ?", (shot["reel_id"], shot["position"], shot["version"])).fetchone():
            raise HTTPException(409, "This shot already has a newer version")
        if not con.execute("UPDATE reels SET redoing = 1 WHERE id = ? AND brand_id = ? AND state IN ('ready', 'needs_person') AND redoing = 0",
                           (shot["reel_id"], brand)).rowcount:
            raise HTTPException(409, "This reel is decided or already being redone")
        video = shot["want"] == "video"
        reason = ("Redo after your comment. This shot asked for video, so it uses a redo clip." if video
                  else "Redo after your comment. This shot did not ask for video, so it uses cheap motion.")
        new = con.execute(
            "INSERT INTO shots (brand_id, reel_id, position, version, role, seconds, on_screen_text, voice_over, motion_prompt, cheap_motion, motion_value,"
            " drift_risk, want, decision, decision_reason, state, comment) SELECT brand_id, reel_id, position, version + 1, role, seconds, on_screen_text,"
            " voice_over, motion_prompt, cheap_motion, motion_value, drift_risk, want, ?, ?, 'rendering', ? FROM shots WHERE id = ?",
            ("video" if video else "cheap", reason, body.comment, shot_id)).lastrowid
    worker.start(worker.run_redo, new)
    return {"shot_id": str(new), "version": shot["version"] + 1}


# ---------- Files ----------

def _file(path: str | None, **options) -> FileResponse:
    if not path:
        raise HTTPException(404, "Not found")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"}, **options)


@app.get("/api/products/{product_id}/photo")
def photo(product_id: int, brand: Brand):
    return _file(mine("products", product_id, brand)["photo_path"])


@app.get("/api/products/{product_id}/cutout")
def cutout(product_id: int, brand: Brand):
    return _file(mine("products", product_id, brand)["cutout_path"])


@app.get("/api/reels/{reel_id}/video")
def reel_video(reel_id: int, brand: Brand, download: bool = False):
    reel = mine("reels", reel_id, brand)
    info = db.one("SELECT p.title, b.mode FROM products p, batches b WHERE p.id = ? AND b.id = ?", reel["product_id"], reel["batch_id"])
    name = "".join(c if c.isalnum() and c.isascii() else "-" for c in info["title"].lower()).strip("-")
    return _file(reel["file_path"], media_type="video/mp4", filename=f"{name}{'-FAKE' if info['mode'] == 'fake' else ''}.mp4",
                 content_disposition_type="attachment" if download else "inline")


@app.get("/api/critic-results/{result_id}/frames/{n}")
def critic_frame(result_id: int, n: int, brand: Brand):
    frames = json.loads(mine("critic_results", result_id, brand)["frames"])
    return _file(frames[n - 1] if 1 <= n <= len(frames) else None)
