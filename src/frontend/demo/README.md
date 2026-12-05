# Presentation demo page

A single web page for the November 2026 client demo and the final presentation, built only on the real backend API. It shows a student's game and the teacher screens with a placeholder style; the real frontend (React, Milestone 2) comes later. This branch (`demo/presentation`, from `demo/client-demo` on today's `main`) is not merged into `main`.

The demo plan, the flow and who does what are in [PLAN.md](PLAN.md).

## Quick start (teammates)

You need Docker Desktop and Node.js (for `npx`); `cloudflared` only to play on a phone. From the repo root:

```
git fetch origin && git switch demo/presentation
cp -n .env.example .env
docker compose down -v
docker compose up -d --build
docker compose logs -f demo-games
```

- **Already have a `.env`?** `cp -n` leaves it as it is, so add the line `LOAD_DEMO_DATA=true` to it yourself. Without it everything starts but no demo data is loaded, and nothing says so.
- **`docker compose down -v` deletes your local database** (and the uploaded media). Do it once on this branch: a database migrated on another branch makes the API fail with `Can't locate revision`.
- **Wait for `demo-games`.** It plays the ten classmates' games (a few minutes, every photo goes through OCR) and ends with `demo-games-1 exited with code 0`. Press Ctrl+C to stop following the log.

Then start the page (step 2 below) and log in with an account from "Before you can play".

## Run it

1. Start the backend from the repo root. Rebuild the image whenever the backend code changed, or the API container can fail on a migration it doesn't know:

   ```
   docker compose up -d --build
   docker compose ps
   ```

   `curl http://localhost:8000/health` should return `{"status":"ok"}`.

2. Start the page:

   ```
   cd src/frontend/demo
   npx vite@6.0.11 --config vite.config.mjs
   ```

   Open http://localhost:5173. Vite forwards `/api/` to the backend at `http://127.0.0.1:8000` (set `API_URL` to change it), so the page and the API share one origin, as they will behind nginx in production.

3. On a phone, use HTTPS: browsers only allow location and camera on secure pages. In a second terminal, with Vite still running:

   ```
   cloudflared tunnel --url http://localhost:5173
   ```

   Open the `https://...trycloudflare.com` address it prints (it changes on every run). The phone doesn't need to be on the same Wi-Fi. For a quick look without location or camera, the `Network:` address Vite prints works on the same Wi-Fi.

## Before you can play

Nothing to set up by hand. With `LOAD_DEMO_DATA=true` in `.env` (copy it from `.env.example`), the API loads the demo data when it starts (`src/backend/app/demo_data.py`, files in `src/backend/demo_data/`):

- **Accounts**, all with the password `Demo1234`: `teacher@demo.co` (staff with content rights, owner of the class), `student@demo.co` (in no class, for joining live), and ten classmates `s1@demo.co` to `s10@demo.co`.
- **Content:** five Japanese Basic locations (COM 316, COM 312, LIB 312, SCI 126, SCI 129), their clue recordings and the 13 feedback phrases.
- **Class:** "JAPN 101 Demo", with the ten classmates enrolled. Once the API is up, the `demo-games` container plays one game for each of them through the API, so the leaderboard, analytics and clue plays have data. It takes a few minutes the first time (`docker compose logs -f demo-games`) and is skipped once the class has games.

**Playing at home.** Set `DEMO_ENTRANCE=lat,lng` in `.env` and restart the API (`docker compose up -d api`): every location's entrance moves there, so Stage 1 ends where you are. Print the room numbers on paper for Stage 2. Remove the line and restart to go back to the campus entrances. Keep your own coordinates out of git: `.env` is never committed.

**Voices.** The clue and feedback recordings are made with VOICEVOX:春日部つむぎ.

- **Emails** (verification, password reset) go to Mailpit at http://localhost:8025, not to real inboxes. Their links open this page on the laptop (`APP_BASE_URL`, http://localhost:5173 by default). Login doesn't need a verified email.

## Files

| File | What it does | Owner |
|---|---|---|
| `index.html`, `styles.css` | Page skeleton; cupcake colours and M PLUS Rounded 1c | Mia |
| `api.js` | Calls `/api/v1` with the access token, renews it with the refresh cookie, turns error bodies into `ApiError` | Mia |
| `audio.js` | One queue for clue and feedback clips, so they never overlap | Mia |
| `i18n.js` | Bilingual prompts and error messages (Japanese first, English underneath) | Mia |
| `ui.js` | Small DOM helpers, toast, confirm dialog | Mia |
| `app.js` | Routes (same paths as the spec, behind `#`), login, register, forgot and reset password and the other email-link pages, home, join a class, new game, leaderboard, history and personal statistics, profile (classes, leaving a class, Practice language, password), account menu | Mia |
| `game.js` | Game screen: Stage 1 navigation, clue-play counts, arrival, pause, reset, quit, reward screen | Mia |
| `teacher.js` | Teacher screens: classes, access codes, archive, settings, analytics, students (remove and restore), clue plays, participation CSV | Mia |
| `photo.js` | Stage 2 camera, upload and OCR result. Currently a stub; the contract is at the top of the file | Eddy |
| `vite.config.mjs` | Dev server and the `/api/` proxy | Mia |

## Spec rules the page keeps

- The clue is audio only, never shown as text; Stage 1 guidance is voice only (feedback plays when the API returns `speak: true`), with no direction or distance on screen.
- Audio starts from a tap; Replay is always there; an expired clue link is fetched again.
- Shuffle, Reset and Quit ask for confirmation; prompts and errors are bilingual.
- The photo comes from a live in-app camera only, no gallery or file picker (`photo.js`).

Report audio problem is on the game screen as the spec describes, but the backend has no report endpoint yet, so Send only says reports aren't sent in this demo. Left out of the page, although the backend has them: Idempotency-Key on uploads, TA invitations, the admin panel. The page offers Basic and Advancing, the two levels the demo content has. Shuffle only swaps in locations the game hasn't had, so with the five demo locations it answers "not enough playable locations" unless `LOCATIONS_PER_GAME` in `.env` is lower (e.g. 2).

## Troubleshooting

- **`Can't locate revision identified by ...` in `docker compose logs api`**: the image is older than the database. Rebuild with `docker compose up -d --build`. Switching back to a branch based on an older `main` gives the same error, because the database is already migrated past it.
- **`http proxy error ... ECONNREFUSED` in the Vite terminal**: the backend isn't running; check `docker compose ps`.
- **No location or camera prompt on the phone**: use the HTTPS tunnel address, and check the phone's settings (iPhone: Location Services for Safari Websites, Safari camera access). The permissions screen shows once per browser; use a private tab to see it again.
- **`.vite/`** is Vite's cache and is ignored.
