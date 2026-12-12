# M1 deliverable demo plan (Dec 2026)

This replaces the presentation plan (`git show origin/demo/presentation:src/frontend/demo/PLAN.md`). The page is the same one on today's `main`, with the screens the backend has gained since: three difficulty levels, audio problem reports, TA invitations, the content manager pages and the admin pages. Items marked **TBD** are still open.

## 1. Rules from the milestone

- **One command to run.** `docker compose up -d --build` starts the API, the database, the jobs, Mailpit and the page (nginx at http://localhost:5173). No Node.js needed. It must work from a clean clone on one Mac (arm64) and one Windows machine (amd64): every image we use is built for both.
- **The video shows only what `main` does.** The page calls the real API; nothing is faked. The demo data loader (`src/backend/app/demo_data.py`) and the page live on this branch only.
- **Every feature in the video is a row of the traceability matrix** (receipts B9, `docs/milestone-1-receipts.md` on `docs/milestone-receipts`), with its requirement, the PR on `main` and its test. The table in section 3 gives the requirement and the PRs for each step, so the matrix can copy them.
- **Receipts are backend only.** The page is a demo and isn't merged into `main`, so it has no frontend receipts.
- **Video at most 10 minutes**, shared with the client.

## 2. Setup

- Start with the README's "Quick start". Everything below loads on its own.
- Accounts (password `Demo1234`): `teacher@demo.co` (owner of the class, with content rights), `ta@demo.co` (a student in no class, invited as TA live: TAs are usually students), `admin@demo.co`, `student@demo.co` (in no class, joins live) and the classmates `s1@demo.co` to `s10@demo.co`.
- Content: Basic has 11 locations (SCI 125-129, SCI 133-136, SCI 142, LIB 312); Basic draws from one building, so a game gets five of the ten in Science and shuffle has spares. Advancing and Challenging have five each (SCI 125, 129, 133, 136, LIB 312). COM 312 and COM 316 have no recordings, so the coverage report shows them as not playable. Recordings: VOICEVOX:春日部つむぎ.
- Class "JAPN 101 Demo": the ten classmates have each played one game (eight Basic, one Advancing, one Challenging), and three reported an audio problem.
- Where we record: **TBD** (campus with the real entrances, or at home with `DEMO_ENTRANCE`). Recording machine and phone: **TBD**.

## 3. Flow to record (about 9 minutes)

Req: the requirement in the spec's table (R1-R12); features beyond it are named by their item (A-number). PRs: the main ones on `main`; the matrix adds the test files.

### Act 1: teacher (laptop, about 1 minute)

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| T1 | My classes | "JAPN 101 Demo" | `GET /teacher/classes` | R9 | #222, #262 |
| T2 | Access code | Generate a code, large on screen, with its use count | `POST`/`GET /teacher/classes/{id}/access-codes` | R9 | #263, #425 |
| T3 | Invite a TA | Invite `ta@demo.co`; status and expiry | `POST /teacher/classes/{id}/staff` | A26 | #481, #482 |

### Act 2: student (phone, about 3.5 minutes)

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| S1 | Join | Type the code from T2 | `POST /me/classes/join` | R12 | #193, #419 |
| S2 | Home | Level, points, streak, daily challenges, badges | `GET /me/engagement`, `/me/achievements` | R8 | #432, #503 |
| S3 | New game | The three levels in the picker; start **Basic** | `POST /games` | R6, R10 | #187, #475, #499 |
| S4 | Clue | Start, then Replay; audio only, never text | `POST /games/{id}/clue-plays` | R2 | #447 |
| S5 | Shuffle | Confirm; the unfinished locations are replaced by others in the same building (once: Science has ten) | `POST /games/{id}/shuffle` | R11 | #283, #284 |
| S6 | Stage 1 | Walk; voice feedback only; "I'm here" | `.../navigation/ping`, `.../confirm-arrival` | R4, R7 | #305, #308, #309 |
| S7 | Photo | Live camera, OCR result, spoken feedback | `POST .../verification/photo` | R5, R7 | #387, #495, #510 |
| S8 | Report audio | Report the clue: "Can't hear it clearly" | `POST /games/{id}/audio-report` | A29 | #567, #582 |
| S9 | Reset | Confirm; a new game with the same class and level and a fresh draw (3 a day) | `POST /games/{id}/reset` | R11 | #279, #280 |
| S10 | Quit and reward | Points, level, badges and streak from the summary | `POST .../quit`, `GET .../summary` | R8 | #277, #351, #581 |
| S11 | Leaderboard and history | The class ranking; the game and personal statistics | `GET /classes/{id}/leaderboard`, `/me/games`, `/me/statistics` | R8 | #363, #349, #432 |

Not recorded but on the page: pause and resume, Advancing and Challenging games, Practice mode, the profile (switch class, leave, Practice language, password), forgot password and resend verification.

### Act 3: teacher (laptop, about 1.5 minutes)

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| T4 | Analytics | Success rate, attempts, time, clue plays per location | `GET /teacher/classes/{id}/analytics` | R9 | #367, #447 |
| T5 | Students | Points, clue plays, streak, difficulty hints; Remove and Restore | `GET /teacher/classes/{id}/students` | R9 | #370, #422, #543 |
| T6 | Clue plays and participation | Who replayed which clue, and the participation table; each with chosen columns, downloaded for Excel | `.../clue-plays`, `.../participation.csv` | R9 | #448, #501 |
| T7 | TA accepts | `ta@demo.co` (a student) accepts on Home; Teaching appears in the menu and the class opens with locations shown by id, since room numbers are the answers | `GET /me/invitations`, `POST .../accept` | A26 | #484, #466 |

### Act 4: content manager (laptop, about 1.5 minutes, as `teacher@demo.co`)

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| C1 | Coverage | Playable locations per level; COM 312/316 have no recording | `GET /content/coverage` | R3, R6 | #285, #295 |
| C2 | Audio reports | The reports by clip (S8 among them); Resolve one | `GET /content/audio-reports`, `POST .../resolve` | A29 | #583, #584 |
| C3 | Location | Edit a location's accepted answers; upload a recording | `PUT /content/locations/{id}`, `POST .../audio` | R3 | #223, #226, #292 |
| C4 | Import | Locations CSV with "Check only", then a clue zip | `POST /content/import/...` | R3 | #287, #301, #303 |

### Act 5: admin (laptop, about 1 minute, as `admin@demo.co`)

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| D1 | New teacher | Staff page: create one; the set-password email in Mailpit; give or remove content rights | `POST /admin/staff` | A27 | #439, #504 |
| D2 | Account support | Accounts page: find a student by clicking their row; change the email, send a password reset | `GET /admin/users`, `PATCH`, `.../reset-link` | A27 | #505 |
| D3 | Class transfer | Staff page: choose teacher, Classes and transfer, give "JAPN 101 Demo" to the teacher made in D1 | `POST /admin/classes/{id}/transfer` | A27 | #506 |
| D4 | Privacy and reports | Accounts page: pick the teacher to see their classes, pick a class to list its owner, TAs and students (sorted in that order), tick some or all and download them; open a student's Details (classes, games, points, badges as tables, full JSON copy for a privacy request); on Staff, deactivate a teacher | `.../export`, `.../deactivate` | A21, A27 | #458, #459, #445 |

Not recorded but on the page: delete (anonymise) an account, content rights on and off.

## 4. Spec rules the page keeps

- The clue is audio only and never shown as text. Stage 1 guidance is voice only: no direction, distance, colour or text hint; feedback plays only when the API returns `speak: true`.
- Audio starts from a tap; clips go through one queue so they never overlap; Replay works at any time, and an expired link is fetched again.
- The photo comes from a live in-app camera (`getUserMedia`), no gallery or file picker; resized to at most 1600 px JPEG before upload.
- Shuffle, Reset and Quit ask for confirmation; permission prompts and errors are bilingual (Japanese first). Login, registration, join and the report dialog are in English.
- Report audio problem covers the clip that played last: the current clue, or the feedback phrase by its code. A second report of the same clip the same day gets 409 ALREADY_REPORTED.

Left out of the page: Idempotency-Key retries on photo uploads (the page sends one key per photo), and the jobs (expire-sessions, purge-media, send-emails), which run in the scheduler container.

## 5. Before recording

1. A clean start: `docker compose down -v`, `docker compose up -d --build`, and wait until `docker compose ps -a demo-games` shows `Exited (0)` (about 7 minutes: every classmate's photo goes through OCR). Start this at least 10 minutes before recording.
2. For the phone, start the tunnel and allow location and camera once.
3. `student@demo.co` must be in no Japanese class, and `ta@demo.co` must have no answered invitation: after a rehearsal, start clean again (step 1).
4. Take one photo before recording: the first OCR read after the API starts takes about 15 s.
5. Keep Mailpit (http://localhost:8025) open in a tab for D1 and D2.

## 6. Submission checklist

- [ ] A clean clone runs with the README's Quick start on one Mac and one Windows machine (#17).
- [ ] Every step recorded in the video is in the traceability matrix with its PRs and tests (B9, owner Eddy).
- [ ] The video is at most 10 minutes and shows only steps from section 3.
- [ ] Receipts say the frontend is a demo, not merged into `main`.
- [ ] Rubric checked item by item and submitted before the deadline (#38).

## 7. Who does what

**TBD.** So far: Mia, the page and the demo data; Eddy, the photo module and the traceability matrix.

## 8. Photo module contract

```js
takePhoto({ gameId, api, audio, container, attemptsLeft }) -> Promise<PhotoResponse>
```

- `container`: the module renders the camera and results inside it; the game screen clears it afterwards.
- Upload with `api.upload(`/games/${gameId}/verification/photo`, formData)`, field `photo`. `api` adds the token.
- Show each result (`match` / `unclear` / `no_match`), play `response.feedback` (a list of `{code, audio_url}`) with `audio.playAll(...)`, and show `attempts_remaining`.
- While `location_result` is null, the location is still open: let the student retake.
- Resolve with the last response once `location_result` isn't null; the game screen then goes to `next`, or to the reward screen when `next` is null.
- Let API errors throw; the game screen shows them.
