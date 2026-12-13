# LingoHunt: M1 deliverable demo page

A single web page for the final milestone video, built only on the real backend API. It shows a student's game, the teacher screens, the content manager pages and the admin pages, with a placeholder style; the real frontend (React, Milestone 2) comes later. This branch (`demo/m1-deliverable`) is `main` plus this page and the demo data, and is never merged into `main`.

The recording plan, the traceability columns and the submission checklist are in [PLAN.md](PLAN.md).

## Run from the image file (TA)

The submitted image is one file, `lingohunt-m1.tar.gz`, with every image the demo uses (API, page, PostgreSQL, Mailpit) for both Apple Silicon Macs (arm64) and Windows or Intel computers (amd64). Docker picks the one for your computer.

You need Docker Desktop (on Windows with the WSL 2 backend, its default) and this branch, which holds `docker-compose.yml` and `.env.example`. Clone it (or download it as a ZIP from GitHub and open a terminal in its folder):

```
git clone -b demo/m1-deliverable https://github.com/COSC-499-W2026/capstone-project-team-12.git
cd capstone-project-team-12
```

1. Load the images (the path is wherever you saved the file):

   ```
   docker load -i lingohunt-m1.tar.gz
   ```

2. Create `.env`: `cp .env.example .env` on macOS or in Windows PowerShell, `copy .env.example .env` in Command Prompt.
3. Start everything, without `--build`, so the loaded images are used and nothing is built or downloaded:

   ```
   docker compose up -d
   ```

4. Wait for `demo-games` (see "Wait for `demo-games`" below), then open http://localhost:5173 and log in with an account from "Demo data". If a port is already in use, see "A port is already in use?" below.
5. To play a game, use a phone: the game needs its location and camera, which a phone browser allows only over HTTPS. Install `cloudflared` once (macOS: `brew install cloudflared`; Windows: `winget install Cloudflare.cloudflared`), then, with the containers up, run:

   ```
   cloudflared tunnel --url http://localhost:5173
   ```

   Open the `https://...trycloudflare.com` address it prints on the phone (it changes on every run; the phone doesn't need to be on the same Wi-Fi). To play away from campus, see "Playing at home" below.

## Build from source (team)

Use this instead of the image file after changing the code, or to build the images yourself. You need Docker Desktop (Mac or Windows; on Windows it needs the WSL 2 backend, its default); `cloudflared` only to play on a phone. From the repo root:

macOS or Linux:

```
git fetch origin
git switch demo/m1-deliverable
cp -n .env.example .env
docker compose down -v
docker compose up -d --build
docker compose logs -f demo-games
```

Windows PowerShell:

```
git fetch origin
git switch demo/m1-deliverable
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose down -v
docker compose up -d --build
docker compose logs -f demo-games
```

Windows Command Prompt: the same, with `if not exist .env copy .env.example .env` as the third line.

Then open http://localhost:5173 and log in with an account from "Demo data".

- **Already have a `.env`?** The third line leaves it as it is, so add the line `LOAD_DEMO_DATA=true` to it yourself. Without it everything starts but no demo data is loaded, and nothing says so.
- **`docker compose down -v` deletes your local database** (and the uploaded media). Do it once on this branch: a database migrated on another branch makes the API fail with `Can't locate revision`.
- **Wait for `demo-games`.** The API is up after about 30 s, but `demo-games` then plays the ten classmates' games, and every photo goes through OCR: about 9 minutes on an M-series MacBook Air, likely longer on a slower machine. If you follow the log while it finishes, it ends with `demo-games-1 exited with code 0`; once it has finished, `docker compose logs` no longer prints that line, so check `docker compose ps -a demo-games`, which shows `Exited (0)`. Press Ctrl+C to stop following the log. You can log in meanwhile, but the class's leaderboard, analytics and audio reports fill up only as the games finish.
- **A port is already in use?** Set another one in `.env` and run `docker compose up -d` again: `WEB_PORT` for this page (then also `APP_BASE_URL`, so email links open it), and `API_PORT`, `MAILPIT_UI_PORT`, `DB_PORT` or `MAILPIT_SMTP_PORT` for the others. The addresses below then use your port.

## What runs

| Container | What it does | Address |
|---|---|---|
| `web` | This page (nginx), forwarding `/api/` to the API so both share one origin | http://localhost:5173 |
| `api` | The backend on `main`; loads the demo data on start | http://localhost:8000/docs |
| `demo-games` | Plays the classmates' games once, then exits | |
| `scheduler` | Sends emails, expires idle games, purges old photos | |
| `mailpit` | Catches every email (verification, reset, set-password, TA invitations). The scheduler sends queued emails once a minute, so an email can take up to a minute to show up | http://localhost:8025 |
| `db` | PostgreSQL 16 | |

Rebuild whenever the backend or the page changed: `docker compose up -d --build`. http://localhost:8000/health should show `{"status":"ok"}`.

**On a phone**, use HTTPS: browsers only allow location and camera on secure pages. Install `cloudflared` once (macOS: `brew install cloudflared`; Windows: `winget install Cloudflare.cloudflared`), then, with the containers up:

```
cloudflared tunnel --url http://localhost:5173
```

Open the `https://...trycloudflare.com` address it prints (it changes on every run). The phone doesn't need to be on the same Wi-Fi.

**Editing the page** needs no rebuild if you use Vite instead of the `web` container: `cd src/frontend/demo && npx vite@6.0.11 --config vite.config.mjs` serves it at http://localhost:5174 with the same `/api/` forwarding. Email links still open port 5173 (`APP_BASE_URL`).

## Demo data

With `LOAD_DEMO_DATA=true` in `.env`, the API loads it when it starts (`src/backend/app/demo_data.py`, files in `src/backend/demo_data/`). All passwords are `Demo1234`.

| Account | Role | Use |
|---|---|---|
| `teacher@demo.co` | staff, content rights | Owns "JAPN 101 Demo"; teacher and content manager pages |
| `ta@demo.co` | student | In no class; the teacher invites them as TA, they accept on Home and get the Teaching pages |
| `admin@demo.co` | admin | Account support, staff accounts, class transfer, export |
| `student@demo.co` | student | In no class, joins live with an access code |
| `s1@demo.co` to `s10@demo.co` | students | Classmates who have played |

- **Content** (Japanese): Basic has 11 locations (SCI 125-129, SCI 133-136, SCI 142, LIB 312); Advancing and Challenging have 5 (SCI 125, 129, 133, 136, LIB 312); all 13 feedback phrases. COM 312 and COM 316 are in `locations.csv` without recordings, so they show as not playable on the coverage page. Recordings are made with VOICEVOX:春日部つむぎ.
- **Class** "JAPN 101 Demo": each classmate has played one game (eight Basic, one Advancing, one Challenging), and three have reported an audio problem, so analytics, the leaderboard, clue plays and the audio report list have data. Skipped once the class has games.
- **New recordings or locations:** replace the zips or the CSV in `src/backend/demo_data/` and rebuild. Only what is missing is added; to drop old locations, start clean with `docker compose down -v`. Clue files are named `ROOM_difficulty_ja.m4a` (e.g. `SCI125_3_ja.m4a`), feedback files `CODE_ja.m4a`.
- **Playing at home:** set `DEMO_ENTRANCE=lat,lng` in `.env` and restart the API (`docker compose up -d api`): every entrance moves there, so Stage 1 ends where you are. Print the room numbers on paper for Stage 2. Keep your coordinates out of git: `.env` is never committed.
- **Shuffle:** a Basic game draws five of the ten Science locations, so one shuffle works. Advancing and Challenging have exactly five, so shuffle answers "not enough playable locations" unless `LOCATIONS_PER_GAME` in `.env` is lower (e.g. 2).

## Pages

| Who | Pages |
|---|---|
| Anyone | Log in, register, forgot and reset password, resend and verify email, set password (new teachers) |
| Student | Teaching (only once they assist a class: that class's codes, analytics, students and clue plays, with locations by id), Home (level, points, streak, challenges, badges, TA invitations), join a class, new game (Basic, Advancing, Challenging; class or Practice), game, reward, leaderboard, history and statistics, profile |
| Staff | My classes (TA invitations), a class: access codes, archive, leaderboard switch, TA invite and remove, analytics, students (remove, restore), clue plays and participation (each: choose columns, download for Excel) |
| Staff with content rights | Content: coverage, audio problem reports (resolve), locations (add, edit, deactivate, clue text, recordings), imports (CSV with dry run, clue and feedback zips). Other staff can read coverage and reports |
| Admin | Accounts, from `GET /admin/users` (every account: search beside the title, classes table per teacher, filter by type, status, teacher or class, sort teachers, TAs and students apart, download; for a chosen account: details as tables with a JSON copy for a privacy request, change email, password reset, delete), Staff, from `/admin/staff` (teachers and admins: create a teacher, the classes each one owns, content rights, deactivate or reactivate, class transfer) |

## Files

| File | What it does | Owner |
|---|---|---|
| `index.html`, `styles.css` | Page skeleton; cupcake colours and M PLUS Rounded 1c | Mia |
| `api.js` | Calls `/api/v1` with the access token, renews it with the refresh cookie, turns error bodies into `ApiError` | Mia |
| `audio.js` | One queue for clue and feedback clips, so they never overlap; remembers the last clip for audio reports | Mia |
| `i18n.js` | Bilingual prompts and error messages (Japanese first, English underneath) | Mia |
| `ui.js` | Small DOM helpers, toast, confirm dialog | Mia |
| `app.js` | Routes (the spec's paths, behind `#`), public pages, student pages, profile, account menu | Mia |
| `game.js` | Game screen: Stage 1, clue plays, arrival, pause, reset, shuffle, quit, audio report, reward screen | Mia |
| `photo.js` | Stage 2 camera, upload and OCR result | Eddy |
| `teacher.js` | Teacher screens: classes, access codes, archive, settings, TAs, analytics, students, clue plays, participation | Mia |
| `report.js` | Report tables: readable column names, sorting, a choice of columns, ticked rows with actions on top, a download for Excel | Mia |
| `content.js` | Content manager screens: coverage, audio reports, locations and clues, imports | Mia |
| `admin.js` | Admin screens: accounts and staff | Mia |
| `Dockerfile`, `nginx.conf` | The `web` image: the page and the `/api/` proxy | Mia |
| `vite.config.mjs` | Optional dev server (port 5174) with the same proxy | Mia |

## Making the image file (team)

Build both platforms on a Mac with Apple Silicon (Docker Desktop with the containerd image store, its default for new installs), from the repo root on an up-to-date `demo/m1-deliverable`:

```
docker buildx build --platform linux/amd64,linux/arm64 -t hunt-api:dev --load src/backend
docker buildx build --platform linux/amd64,linux/arm64 -t hunt-web:dev --load src/frontend/demo
docker pull --platform linux/amd64 postgres:16
docker pull --platform linux/arm64 postgres:16
docker pull --platform linux/amd64 axllent/mailpit:v1.35.0
docker pull --platform linux/arm64 axllent/mailpit:v1.35.0
docker save --platform linux/amd64 --platform linux/arm64 hunt-api:dev hunt-web:dev postgres:16 axllent/mailpit:v1.35.0 | gzip > lingohunt-m1.tar.gz
```

The amd64 build runs under emulation, so it takes longer. `--platform` on `docker save` keeps out the other platforms PostgreSQL and Mailpit list but we never pulled. `docker save` and `gzip` print nothing while they run; the file grows until the prompt comes back. Before submitting, check the file on one Mac and one Windows machine with "Run from the image file": remove the images first (`docker compose down -v --rmi all`), and `docker compose up -d` must not build or pull anything.

## Troubleshooting

- **`Can't locate revision identified by ...` in `docker compose logs api`**: the database was migrated by another branch. Start clean with `docker compose down -v` and `docker compose up -d --build`.
- **`port is already allocated`**: another program uses that port (for 5173 often an old Vite, for 5432 a local Postgres). Stop it, or move ours as in "A port is already in use?" above.
- **The page shows "Bad Gateway"**: the API isn't up yet or failed; check `docker compose ps` and `docker compose logs api`.
- **No location or camera prompt on the phone**: use the HTTPS tunnel address, and check the phone's settings (iPhone: Location Services for Safari Websites, Safari camera access).
- **"Not enough playable locations"** when starting or shuffling: see "Shuffle" above, or check the coverage page.
