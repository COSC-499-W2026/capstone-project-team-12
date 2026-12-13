# LingoHunt (Team 12)

## Milestone 1 submission

The Docker image and the video for Milestone 1 are built from the [`demo/m1-deliverable`](https://github.com/COSC-499-W2026/capstone-project-team-12/tree/demo/m1-deliverable) branch, which adds a demo web page and demo data to this backend. To run it, follow [that branch's demo README](https://github.com/COSC-499-W2026/capstone-project-team-12/blob/demo/m1-deliverable/src/frontend/demo/README.md).

## Project Structure

```
.
├── docs                      # Documentation
│   ├── contract              # Team contract
│   ├── minutes               # Minutes from team meetings
│   ├── proposal              # Project proposal
│   ├── architecture          # Exported architecture diagram and DFDs
│   ├── a13-daily-challenges.md  # How A13 daily challenges are generated
│   ├── api-conventions.md    # API naming, error format and pagination
│   ├── ocr-spike.md          # OCR spike findings
│   └── ocr-spike-labels.csv  # Expected room for each OCR spike photo
├── src
│   ├── backend               # FastAPI service (M1)
│   └── frontend              # React + TypeScript web app (M2)
├── tests
│   ├── backend               # pytest for the backend
│   ├── utils                 # pytest for the scripts in utils/
│   ├── frontend              # Vitest component tests (M2)
│   └── e2e                   # Playwright end-to-end tests (M2)
├── utils                     # Scripts: dependency check (dep_graph.py), OpenAPI export (export_openapi.py), GPS replay (gps_replay.py), OCR spike (ocr_spike.py)
└── README.md
```

## System Design

All diagrams are drawn in draw.io. The source files are in our shared Google Drive folder, [DFD & System Architecture](https://drive.google.com/drive/folders/1nHJDhfVOvWCLNEbqzlOMssgTrlTugm7J?usp=sharing). Updated December 2026 to match `main`; the exported SVGs below are the current versions, and the draw.io sources are in the Drive folder.

### System Architecture

![System architecture](docs/architecture/system_architecture.svg)

Milestone 1 is the backend only. API consumers (Swagger UI at `/docs`, whose OpenAPI spec at `/openapi.json` can be imported into Postman, and the GPS replay script) call the FastAPI backend over HTTPS with a JWT. In Milestone 2 the React web app (student app, teacher portal and admin panel) is added behind nginx.

Inside the backend container, the routers under `/api/v1` handle requests and pass them to five components. The components share a core (`config`, `db`, `errors`, `models` and shared `services` such as storage, email, audio and rate limiting), and they only call each other through each component's `interface.py`, which `utils/dep_graph.py --check` enforces in CI. Data lives in PostgreSQL 16 (stores D1 to D7) and a media volume (D8) for clue audio, feedback audio and photos. A scheduler container runs the CLI jobs (`send-emails` every minute, `expire-sessions` every 5 minutes and `purge-media` daily) and emails go out through an SMTP provider.

Each major component has its own Level 2 DFD.

| Component | Code package | Owner | What it does | DFD Level 2 |
|---|---|---|---|---|
| 1.0 Auth & Accounts | `app/accounts` | Kaedyn | Sign-up, login, refresh and logout, email verification, password reset and set-password, profile, staff accounts, account support and class transfer, teaching assistant management, sending queued emails, privacy export and anonymisation | [1.0 Manage accounts](docs/architecture/dfd_level2_manage_accounts.svg) |
| 2.0 Game Session | `app/game` | Mia | Starts a session and draws 5 locations (a Basic game from one building), serves clues, processes GPS pings and gives closer/farther feedback, confirms arrival, pause/resume/quit/reset/shuffle, finishes locations, records clue plays, game history and summary (with the streak), records audio problem reports (finds the clip that played and hands it to 5.0), expires idle sessions | [2.0 Run game sessions](docs/architecture/dfd_level2_run_game_sessions.svg) |
| 3.0 Photo Verification | `app/verification` | Eddy | Checks and re-encodes photo uploads, queues OCR (at most 2 reads at once; 503 `OCR_BUSY` if 10 are already waiting), reads the room number, applies the decision table (match, unclear, no match), records whether the photo has camera EXIF, and purges old photos (the daily `purge-media` job deletes photos after 90 days and clears stored responses 24 h after a location finishes; deleting an account deletes the student's photos) | [3.0 Verify sign photos](docs/architecture/dfd_level2_verify_sign_photos.svg) |
| 4.0 Class & Engagement | `app/engagement` | Fabiha | Classes, access codes, joining and leaving, archiving a class, removing or restoring a student; points, streaks, daily challenges, achievements, leaderboard, analytics and participation export | [4.0 Manage classes & engagement](docs/architecture/dfd_level2_manage_classes_engagement.svg) |
| 5.0 Content Management | `app/content` | Eddy | Locations and entrance points, clue text and audio upload, bulk imports, coverage report, audio problem reports (saves a student's report, lists reports by clip for staff, and content managers see the notes and mark a clip's reports resolved) | [5.0 Manage content](docs/architecture/dfd_level2_manage_content.svg) |

### Data Flow Diagrams

![Level 0 (context diagram)](docs/architecture/dfd_level0_context.svg)

Level 0 (context diagram): the whole system as one process (0 Run LingoHunt Game System), with its five external entities: Student, Teacher / TA, Admin, Content Manager (a staff account with content rights) and Email Provider. The scheduler is not an external entity: it runs inside our system as the scheduler container.

![Level 1 (overview)](docs/architecture/dfd_level1_overview.svg)

Level 1 (overview): the five components (1.0 Manage accounts, 2.0 Run game sessions, 3.0 Verify sign photos, 4.0 Manage classes & engagement and 5.0 Manage content), the data flows between them, the data stores D1 to D8 and the scheduler container with its jobs (1.5 Send queued emails, 2.8 Expire idle sessions and 3.6 Purge old photos).

Level 2: one diagram per architecture component, linked in the table above. Each one breaks its component into numbered processes (for example 2.1 Start session to 2.10 Record audio report).

![1.0 Manage accounts](docs/architecture/dfd_level2_manage_accounts.svg)

![2.0 Run game sessions](docs/architecture/dfd_level2_run_game_sessions.svg)

![3.0 Verify sign photos](docs/architecture/dfd_level2_verify_sign_photos.svg)

![4.0 Manage classes & engagement](docs/architecture/dfd_level2_manage_classes_engagement.svg)

![5.0 Manage content](docs/architecture/dfd_level2_manage_content.svg)

How to read the Level 1 and Level 2 diagrams:
- Data stores use the same numbers in every diagram: D1 Users & Auth, D2 Email Outbox, D3 Classes & TAs, D4 Content, D5 Game Sessions, D6 Photo Attempts, D7 Points & Engagement and D8 Media Storage. A store marked with `*` is drawn again on the same diagram.
- Level 1 does not draw 1.8 Export user data and 1.9 Anonymise account, which read or clear D2, D3 and D5 to D8, or 4.0 reading drawable locations from D4 for the Campus Master badge; see the Level 2 diagrams.
- Dashed circles labelled "Other DFD" show data that goes to or comes from another component. For example, 2.0 sends each location result to 4.0, which sends back the updated points, streak and badges.

## Running Locally

Requirements: Docker Desktop (Mac or Windows) or Docker Engine (Linux). On Windows, Docker Desktop needs the WSL 2 backend (its default).

macOS, Linux or Windows PowerShell:

```bash
cp .env.example .env
docker compose up --build
```

Windows Command Prompt: `copy .env.example .env`, then `docker compose up --build`.

| Service | URL | Purpose |
|---|---|---|
| api | http://localhost:8000/health, http://localhost:8000/docs | FastAPI backend and its OpenAPI docs |
| db | localhost:5432 | PostgreSQL 16 |
| mailpit | http://localhost:8025 | Catches emails sent in development |
| scheduler | (no port) | Runs scheduled jobs with supercronic |

If `docker compose up` says a port is already allocated (for example, Postgres already runs on the computer), set another one in `.env` (`DB_PORT`, `API_PORT`, `MAILPIT_UI_PORT`, `MAILPIT_SMTP_PORT`) and run it again. The URLs above then use that port.

Database migrations run automatically when the api container starts. To create the first admin account, run `docker compose exec api python -m app.cli create-admin --email admin@example.com --username admin` (it asks for the password twice).

### Behind a reverse proxy

Uvicorn takes the client IP from `X-Forwarded-For` only when the request comes from an address in `FORWARDED_ALLOW_IPS` (default `127.0.0.1`). Logins, sign-ups and requests without a token are rate limited per IP, so behind nginx:

- don't publish port 8000 to the outside. `docker-compose.yml` publishes `${API_PORT:-8000}:8000` for local development; behind nginx, bind it to `127.0.0.1:${API_PORT:-8000}:8000`, or use `expose` if nginx runs in the same compose network. A client that reaches 8000 directly could otherwise send a fake `X-Forwarded-For` and get a fresh limit;
- set `FORWARDED_ALLOW_IPS` in `.env` to the one address nginx connects from, never a whole subnet or `*`:
  - nginx in the same compose network: that container's address. Give it a fixed one (`ipv4_address`), since container addresses can change on restart;
  - nginx on the host: the compose network's gateway, not `127.0.0.1`. Find it with `docker network inspect <project>_default --format '{{(index .IPAM.Config 0).Gateway}}'`. Docker picks this subnet itself, so it differs between machines;
- check it: with the wrong address, every request seems to come from nginx, so all users share one login limit;
- have nginx pass the client's address:

```nginx
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
proxy_set_header X-Forwarded-Proto $scheme;
```

## Backend Development

The backend uses Python 3.11 in a virtual environment (venv).

```bash
cd src/backend
python3.11 -m venv .venv
source .venv/bin/activate            # Windows: see below
pip install -r requirements-dev.txt  # pinned runtime and development packages

pytest                               # tests (in tests/backend and tests/utils)
pytest -n auto                       # same, in parallel (the database user needs CREATEDB)
ruff check . ../../tests ../../utils   # lint
ruff format . ../../tests ../../utils  # format
mypy                                 # type check (strict)
python ../../utils/dep_graph.py --check  # dependency rules between components
alembic revision --autogenerate -m "describe change"   # new migration
```

To run the API from the venv with live reload (database and Mailpit still in Docker):

```bash
docker compose up -d db mailpit
alembic upgrade head
uvicorn app.main:app --reload        # http://localhost:8000/docs
```

These commands don't read the root `.env`. If you changed `DB_PORT` there, first set `DATABASE_URL=postgresql+psycopg://hunt:hunt@localhost:5433/hunt` (with your `DB_PORT`) in the same shell, and `SMTP_PORT` if you changed `MAILPIT_SMTP_PORT`. This applies to `pytest` too.

On Windows, use these steps to create and activate the venv. The other commands are the same, and paths like `../../tests/backend` work with forward slashes on Windows too.

- Create: `py -3.11 -m venv .venv`
- Activate in cmd: `.venv\Scripts\activate.bat`
- Activate in PowerShell: `.venv\Scripts\Activate.ps1` (if PowerShell blocks the script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once)

Adding a package: add it to `dependencies` (or `dev`) in `pyproject.toml`, install it with `pip install`,
then add its exact version (`pip freeze`) to `requirements.txt` or `requirements-dev.txt` in the same commit.
Never commit `.venv/`.

### Module dependencies

Feature code goes in one package per component from the architecture diagram: `accounts` (1.0),
`game` (2.0), `verification` (3.0), `engagement` (4.0) and `content` (5.0). Shared code sits next
to them: `config`, `db`, `errors` (`AppError` and the error codes), `models` (all ORM models, since
the schema is shared) and `services` (services used by several components, such as storage, email
and rate limiting). So does the entry layer (`main`, `api`, and `cli` for the scheduled jobs). A component may
use another component only through its `interface.py`, and components never import each other in a
cycle. A flow across two components lives in a service of the component allowed to import the
other (game ends a class's games through engagement), and the route calls that one service. Only
the entry layer (and the email job) commits or rolls back the session. The full list of rules is
at the top of `utils/dep_graph.py`.

```bash
python utils/dep_graph.py --graph --check   # draw the graph and fail if a rule is broken (as in CI)
python utils/dep_graph.py --graph           # only draw docs/architecture/dependency-graph.md
```

The graph is generated from the imports and published on Netlify when a merge to main changes the site (at most 19 deploys a billing cycle, the free plan's limit), at [https://cosc499-team12.netlify.app/graph.html](https://cosc499-team12.netlify.app/graph.html). `docs/architecture/dependency-graph.md` is git-ignored, so there is no file to commit.

The API reference is generated from the FastAPI routes in the same way and published at [https://cosc499-team12.netlify.app/api.html](https://cosc499-team12.netlify.app/api.html).

### GPS replay

`utils/gps_replay.py` plays a recorded walking route against a student's game through the API, as the app would, and prints the feedback code returned for each ping. The route is a CSV:

```csv
t_s,lat,lng,accuracy_m
0,49.94120,-119.39480,8
5,49.94114,-119.39480,8
```

`t_s` is the time in seconds since the start (at least 2 s between rows, the ping rate limit) and `accuracy_m` the GPS accuracy in metres. The positions must lead to the game's current location, since the API never returns its coordinates. The server compares distances about 25 s apart, so the route plays in real time.

Run it from the repository root (not `src/backend`), with the backend running:

```bash
GPS_REPLAY_PASSWORD=... python utils/gps_replay.py route.csv --email student@example.com
python utils/gps_replay.py route.csv --email student@example.com --game <game id> --confirm
```

Without `--game` it uses the student's open game. `--confirm` confirms arrival on the first ping that allows it. `--base-url` defaults to http://localhost:8000. The password comes from `GPS_REPLAY_PASSWORD`, or the script asks for it. It stops when the game changes (paused, ended, another location), the login stops working, the server can't be reached, or an answer is unusable; a refused ping such as 429 is shown and skipped. Exit codes: 0 played (or arrived), 1 stopped or no ping accepted, 2 bad route file.

## Team Contract

Our team contract can be found [here](docs/contract/team-contract.docx).

## Project Proposal

Our project proposal can be found [here](docs/proposal/project-proposal.docx).

## Weekly Logs

Weekly logs are not on `main`. They are on the [`weekly-logs`](https://github.com/COSC-499-W2026/capstone-project-team-12/tree/weekly-logs) branch: `logs/<StudentName>/week-K.md` for individual logs and `logs/team/week-K.md` for team logs.
