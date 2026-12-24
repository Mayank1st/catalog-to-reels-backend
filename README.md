# Catalog to Reels

Turns a store catalog into five vertical video reels (1080x1920, 10 to 15 seconds). Agents pick the products, write the shots, ration a tiny free video allowance, and check every clip against the real photo. A person approves the result.

Runs on one computer, for $0. **This repo is the backend and the starting point.** The screens are in [catalog-to-reels-frontend](https://github.com/Mayank1st/catalog-to-reels-frontend); `run.sh` fetches them for you.

![The dashboard while five reels are being made](screenshots/dashboard.jpg)

![Reviewing a reel, with the critic's frames next to the real photo](screenshots/review.jpg)

*Both screenshots are from fake AI mode, so the agents' answers and the video clips in them are stand-ins.*

## Run it step by step

| Needs | Version |
|---|---|
| Python | 3.13 |
| Node | 22 or newer |
| ffmpeg | any recent version |
| git | only if the frontend folder is not already next to this one |

For development. The backend and the frontend each run in their own terminal, and both reload when you save a file.

### Backend

**1. Get the code**

```bash
git clone https://github.com/Mayank1st/catalog-to-reels-backend.git
```

```bash
cd catalog-to-reels-backend
```

**2. Create a virtual environment**

```bash
python3.13 -m venv .venv
```

**3. Activate it.** Do this again in every new terminal.

```bash
source .venv/bin/activate
```

**4. Install the packages**

```bash
pip install -r requirements.txt
```

**5. Create the settings file.** It starts in fake AI mode, so no key is needed.

```bash
cp .env.example .env
```

**6. Download the voice and word-timing models.** Once, about 500 MB.

```bash
python scripts/setup_models.py
```

**7. Start the server.** It creates the database, `db.sqlite` in this folder, and the two demo logins by itself.

```bash
uvicorn app.main:app --reload --reload-dir app --port 8000
```

The API is now on http://localhost:8000, and its docs are on http://localhost:8000/docs.

Next time, only steps 3 and 7 are needed. For a live batch, leave out `--reload`, because saving a file restarts the server.

### Frontend

Open a second terminal and follow the steps in the [frontend README](https://github.com/Mayank1st/catalog-to-reels-frontend#run-it-step-by-step). Then open http://localhost:3000.

### Log in

| Brand | Username | Password |
|---|---|---|
| Pinecrate | `pinecrate` | `pinecrate-demo` |
| Lowtide | `lowtide` | `lowtide-demo` |

## Or run it with one command

This does all the steps above and starts both parts.

```bash
git clone https://github.com/Mayank1st/catalog-to-reels-backend.git
cd catalog-to-reels-backend
./run.sh
```

Then open http://localhost:3000 and log in as `pinecrate` / `pinecrate-demo` or `lowtide` / `lowtide-demo`.

The first run installs packages, downloads the voice and word-timing models (about 500 MB) and builds the web app. Later runs start in seconds. `run.sh` uses the folder `../catalog-to-reels-frontend`, and clones it there from `FRONTEND_REPO` if it is missing. `./run.sh api` starts only the API. If a port is taken, set `API_PORT` or `WEB_PORT` in `.env`.

## Fake and live mode

**It starts in fake AI mode.** No key is needed and no AI service is called. The voice, word timings, captions, music and editing are real; the agents' answers and the "video" clips are stand-ins, labelled in the app, in the log, inside each reel and in the file name.

**Live mode** needs two free accounts with no card:
1. Put `GROQ_API_KEY` ([Groq](https://console.groq.com/keys)) and `HF_TOKEN` ([Hugging Face](https://huggingface.co/settings/tokens), Read access) in `.env`
2. Set `AI_MODE=live`
3. Check both: `.venv/bin/python scripts/check_providers.py` (uses at most 1 of about 6 daily clips)
4. Compare the token caps in `.env` with [your Groq limits](https://console.groq.com/settings/limits)

A live batch takes about 14 minutes on Groq alone. The critic sets the pace, with one check a minute. One check takes almost 5,000 tokens from Groq's limit, although Groq's usage numbers say about 2,800, so the ledger books the higher number. One batch needs most of a day's free tokens for the model that sees pictures.

Live mode sends product photos to Groq and to a public Hugging Face Space. Use demo products only.

**Try it:** log in as Pinecrate, import from mock.shop, press "Make 5 reels". Log in as Lowtide and choose `sample_data/brand_b.csv` (made-up names on mock.shop photos) to see the CSV import and the brand separation.

## Tech, and why

| Choice | Why |
|---|---|
| FastAPI and plain Python threads | One process. The steps are ordinary code that can be read from top to bottom, with no queue or agent framework |
| SQLite, through SQLAlchemy 2.0 | One file and nothing to install. Its write lock is what makes the budget hold when shots run at once, so every write begins with `BEGIN IMMEDIATE` ([session.py](app/db/session.py)) |
| bcrypt | Passwords are saved only as a slow, salted hash |
| Alembic | Every change to the tables is a numbered file. The app applies new ones when it starts |
| Pydantic | Every request, reply, agent answer and setting is a checked type before any code acts on it |
| Groq: `gpt-oss-120b` for text, `qwen3.8-27b` for pictures | Free, fast, and answers in a fixed schema. Another service with the same API can replace it from `.env` |
| Wan 2.2 on a public Hugging Face Space | Real image-to-video for $0: about 6 clips a day |
| Kokoro and Whisper, on this computer | Voice and word timings with no quota |
| Pillow and ffmpeg | Exact control of every frame, and product pixels stay untouched |
| Next.js, in its own repo | Screens only. It holds no keys and no rules |

## How it works

```mermaid
flowchart TD
    U[Browser] --> N[Next.js: six screens, UI only]
    N -->|forwards /api and the cookie| W[FastAPI: login, brand rules, API, files]
    W --> DB[(SQLite: state, budget, AI call log)]
    DB --> P[Planner: pick 5]
    P --> D[Director: 3 shots each]
    D --> B[Budget agent: scores all 15 shots]
    B --> G{Code: among the best 3, one per reel, and units reserved?}
    G -->|yes| V[Wan 2.2 image-to-video]
    G -->|no| M[Cheap motion from the still]
    V -->|failed| M
    V --> C[Critic: 5 frames against the photo]
    M --> C
    C -->|not passed, first time| X[Redo once] --> C
    C -->|not passed twice, or not checked| H[Needs a person]
    C -->|passed| A[Voice, captions, music, ffmpeg]
    H --> A
    A --> Q[Review queue]
    Q -->|comment on one shot| D1[Director rewrites that shot] --> G
```

**The agents never talk to each other.** Each reads its input from the database and returns one typed answer (a Pydantic model), which is saved. The worker, plain code, decides what happens next. So a run can stop anywhere and carry on, and every hand-over can be read in the database.

| Agent | Answers | What code checks or decides |
|---|---|---|
| Planner | 5 products with a reason | In this catalog, all different, no shared photo |
| Director | Hook, hero and call to action | Order, length, word limits, exact price |
| Budget | Motion value, drift risk and a wish per shot | Sorts by value minus risk and grants the best 3, at most one per reel. The best 2 always get a clip, the third only if its value is above its risk. **The model ranks; code spends** |
| Critic | Shape, colour, logo, added objects | Anything short of a clean pass is not a pass |

## Folders

```
app/
  main.py          puts the app together
  api/             deps (session, user, brand), errors, v1/routes: one file per kind of thing
  schemas/         what requests and replies look like
  services/        the rules: auth, catalog, csv_import, batch, batch_response, review, quota,
                   ledger (budget), video_grants (who gets video), progress (what the workers save)
  repositories/    the only place with queries
  models/          the tables
  workers/         background work: runner, catalog import, batch, reel, shot; facts (what agents are
                   told) and ledger_caller (connects the agents to the ledger)
  agents/          planner, director, budget, critic; their prompts and answer types
  integrations/    the agents' model (Groq), Wan video, mock.shop, photo downloads, and the fakes
  media/           cut-out, set, frames, captions, voice, music, final edit
  db/              connections and transactions, start-up, demo users
  core/            settings, security, exceptions, logging, clock, price format
migrations/        Alembic
tests/             unit, integration
```

A request goes route -> service -> repository -> model. Workers call services, agents, media and integrations. `tests/unit/test_layers.py` fails if a file reaches past its neighbour.

**Start reading here:**

1. [workers/batch.py](app/workers/batch.py): the steps of a batch from top to bottom
2. [workers/shot.py](app/workers/shot.py): voice, clip and critic for one shot
3. [services/ledger.py](app/services/ledger.py): the one door for every AI call (budget, duplicates, retries, log)
4. [services/video_grants.py](app/services/video_grants.py): how code decides which shots get real video
5. [api/v1/routes/batches.py](app/api/v1/routes/batches.py) and [services/batch.py](app/services/batch.py): one request from route to database

## Settings

All in `.env`, explained in [.env.example](.env.example). `run.sh` makes the file on the first run.

| Setting | For |
|---|---|
| `AI_MODE` | `fake` or `live` |
| `GROQ_API_KEY`, `HF_TOKEN` | Your keys, needed only for live |
| `TOKENS_PER_MINUTE` (text model, 7,800), `VISION_TOKENS_PER_MINUTE` (picture model, 5,300), `TOKENS_PER_DAY` (each model), `VIDEO_UNITS_PER_DAY` | Your own caps, kept below the free limits |
| `LLM_BASE_URL`, `TEXT_MODEL`, `VISION_MODEL`, `TEXT_REASONING`, `VISION_REASONING` | Which models the agents use |
| `FRONTEND_REPO`, `API_PORT`, `WEB_PORT` | Where the web app comes from, and the ports |

## API

The login cookie decides the brand. Anything of another brand is a 404.

| Route | Does |
|---|---|
| `POST /api/login`, `POST /api/logout`, `GET /api/me` | Session |
| `GET /api/catalog` | Products and the state of the last import |
| `POST /api/catalog/import/mock-shop`, `POST /api/catalog/import/csv` | Start an import |
| `GET /api/run-token`, `POST /api/batches` | Start a batch. The same token twice gives the same batch |
| `GET /api/batches/{id or latest}` | Everything about a batch: reels, shots, decisions, critic results |
| `POST /api/batches/{id}/retry` | Try a failed batch again |
| `POST /api/reels/{id}/decision` | Approve or reject |
| `POST /api/shots/{id}/redo` | Redo one shot with a comment |
| `GET /api/quota` | What is left of the free limits |
| `GET /api/reels/{id}/video`, `/api/products/{id}/photo`, `/api/products/{id}/cutout`, `/api/critic-results/{id}/frames/{1-5}` | Files |

**Where the contract lives:** in `app/schemas`. With the app running, http://localhost:8000/docs shows every request, reply and error. The frontend's `src/types` describes the same shapes by hand. This repo decides; change both together. `app/media/stage.py`, `colour.py`, `captions.py` and the frontend's `reel-layout.ts`, `reel-title.ts` and `color.ts` also share the numbers that place the product, so the preview looks like the reel.

## The rules, and where they are proven

| Rule | How it holds | Test |
|---|---|---|
| Two brands stay apart | The brand comes from the login cookie. Every row is looked up by id **and** brand; anything else is 404 | `test_r1_isolation.py` |
| Same batch twice | The start form carries a signed one-time token, unique per brand in the database | `test_r2_idempotency.py` |
| Hard budget | Video in GPU-seconds, agents in tokens. "Is there room?" and "book it" happen in one `BEGIN IMMEDIATE` transaction, before the call | `test_r3_budget.py` |
| Crash and resume | Every step is saved; a clip is renamed into place only when complete; a video job's id is saved before the job is sent, and one clip at a time is booked | `test_r4_resume.py` (kills the real process) |
| Provider failure or 429 | 3 attempts, waiting 2 s then 8 s, or as the provider asks. A video try that may have cost a clip is not repeated. Then cheap motion or "needs a person" | `test_r5_fallback.py`, `test_video_costs.py` |
| Critic catches a change | Three clips that must fail (two are real Wan clips), one that must pass, with the real model. Run live on 2026-12-24: 4 of 4 right | `scripts/critic_example.py`, answers in [evidence/critic](evidence/critic/result.json) |
| Every AI call is logged | The booking row is the log row | `test_r7_logging.py` |

```bash
.venv/bin/python -m pytest
```

The rule tests are in `tests/integration`. Tests use the fakes and tiny media, so they spend no quota.

After a change in `app/models`, make its migration. The app applies it at the next start:

```bash
.venv/bin/python -m alembic revision --autogenerate -m "what changed"
```

## Evidence

| File | Shows |
|---|---|
| [evidence/tests.txt](evidence/tests.txt) | Output of all 153 tests, rules 1 to 5 included |
| [evidence/sample_reel_FAKE.mp4](evidence/sample_reel_FAKE.mp4) | One finished reel from fake AI mode: real voice, captions, music and editing, no AI video |
| [evidence/five_reels_FAKE_frames.jpg](evidence/five_reels_FAKE_frames.jpg) | One frame a second from the five reels of a fake-mode batch |
| [evidence/crash_and_resume.txt](evidence/crash_and_resume.txt) | Log of a backend killed in the middle of a clip, then resumed. No clip was sent twice |

### The five live reels

Made in one live batch on 2026-12-24, in 5 minutes. It is the batch in the screen recording. The video files are not in this repo: they are handed in together with the recording.

| Reel | Real AI video | Budget agent's score |
|---|---|---|
| High Top Sneakers | Hook | 8 - 4 = 4 |
| Women's T-shirt | Hook | 5 - 3 = 2 |
| Black Sunnies | Hero | 6 - 5 = 1 |
| Puffer Jacket | None, free motion | Did not ask |
| Beanie | None, free motion | Did not ask. Its hero shot was redone after a comment |

The critic checked and passed all 16 clips, the three AI videos included.

An earlier live batch the same day showed real drift: a shoe that disappeared and an invented label. That is why the camera may now only move straight closer, and why the critic counts the items in every frame.

## Good to know

- **Two models, two allowances.** The planner and budget agents use a text model, the director and critic one that sees pictures. Each has its own free tokens. A call books an estimate, waits until the minute has room, and is corrected to the real number afterwards.
- **Unknown means spent.** If a video call times out, its units stay booked, because the provider may have done the work. A request that never arrived, or that the provider refused before using a GPU, costs nothing.
- **The product is never repainted.** Reels place a cut-out of the real photo on a coloured set. Three fixed looks (colour, text position, shape) take turns by rank, so five reels do not look like one template. Cut-outs are made at import with macOS Vision. A product that cannot be cut out cleanly, and every product on other systems, is shown as a photo card.
- **A failed redo never loses the old reel.** The shot says what went wrong and keeps its earlier clip.
- If the API stops, the web app keeps the last data and says "Reconnecting". Start the API again with `./run.sh api`.

## Limits

- The free allowances are small: about 6 video clips and 195K tokens a day for each model. One full batch a day is the practical size.
- Clean product cut-outs need macOS. Elsewhere every product is shown as a photo card.
- The public video Space can be slow, busy or gone. Then the shot uses cheap motion and says so.
- One computer, one process. For a large catalog the planner sees shorter descriptions, and then only the newest products that fit in one minute's tokens.
- Demo logins only: there is no sign-up or password reset.

## What I'd do next

- Run the critic on a labelled set of good and bad clips, to know its miss rate instead of trusting examples.
- Add a second video provider behind the same function; one free community Space is a single point of failure.
- Move jobs to their own process and Postgres once more than one computer is needed.
- Learn from the review queue: feed rejected reels and comments back to the director.

## Credits

Voice: Kokoro (Apache 2.0). Word timings: Whisper, through faster-whisper (MIT). Video: Wan 2.2 (Apache 2.0). Font: Archivo (Open Font License, in `assets/fonts`). Photos: mock.shop. The music is generated by `app/media/music.py`.
