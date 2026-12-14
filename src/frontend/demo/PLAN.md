# M1 deliverable demo plan (Dec 2026)

What the video shows, which requirement and PRs each step covers, and how the image file is made. Setup, accounts and demo data are in the [README](README.md).

## 1. Rules from the milestone

- **One image file, one command.** `lingohunt-m1.tar.gz` holds every image (API, page, PostgreSQL, Mailpit) for arm64 and amd64; the TA runs `docker load` and `docker compose up -d` (README, "Run from the image file"). It must run on one Mac and one Windows machine.
- **The video shows only what `main` does.** The page calls the real API. The page and the demo data loader live on this branch only.
- **Every step in the video is a row of the traceability matrix** (receipts B9), with its requirement, PRs and tests. The tables in section 2 give the requirement and PRs.
- **Receipts are backend only**: the page is a demo, not merged into `main`.
- **Video at most 10 minutes**, shared with the client.

## 2. The video (16 slides, about 9:30)

The deck is presented aloud; the student, content and admin parts play as screen recordings, the teacher and the extra student and admin parts are screenshots.

| # | Slide | Speaker | Time |
|---|---|---|---|
| 1-3 | Title, Why, How | Kaedyn | 0:35 |
| 4 | Teacher: set up a class (Act 1) | Fabiha | 0:40 |
| 5 | Student video (Act 2) | Eddy | 2:36 |
| 6 | Fits between classes: pause and resume, levels, Practice, profile | Mia | 0:45 |
| 7 | Teacher: read the results (Act 3) | Fabiha | 1:00 |
| 8 | Content video (Act 4) | Eddy | 0:54 |
| 9 | Admin video (Act 5) | Kaedyn | 0:44 |
| 10 | Admin: emails and more tools | Kaedyn | 0:30 |
| 11 | Fair for every student | Mia | 0:15 |
| 12 | Reliable on a real campus | Eddy | 0:15 |
| 13-16 | How LingoHunt is built, Three decisions, What's next, Thanks | Mia | 1:15 |

Req: the requirement in the spec's table (R1-R12); features beyond it are named by their item (A-number).

### Act 1, slide 4 (Fabiha, screenshots): teacher sets up a class

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| T1 | My classes | "JAPN 101 Demo" | `GET /teacher/classes` | R9 | #222, #262 |
| T2 | Access code | Generate a code, large on screen, with its use count | `POST`/`GET /teacher/classes/{id}/access-codes` | R9 | #263, #425 |
| T3 | Invite a TA | Invite `ta@demo.co`; status and expiry | `POST /teacher/classes/{id}/staff` | A26 | #481, #482 |

### Act 2, slide 5 (Eddy, video): a student plays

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


### Act 3, slide 7 (Fabiha, screenshots): the teacher reads the results

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| T4 | Analytics | Success rate, attempts, time, clue plays per location | `GET /teacher/classes/{id}/analytics` | R9 | #367, #447 |
| T5 | Students | Points, clue plays, streak, difficulty hints; Remove and Restore | `GET /teacher/classes/{id}/students` | R9 | #370, #422, #543 |
| T6 | Clue plays and participation | Who replayed which clue, and the participation table; each with chosen columns, downloaded for Excel | `.../clue-plays`, `.../participation.csv` | R9 | #448, #501 |
| T7 | TA accepts | `ta@demo.co` (a student) accepts on Home; Teaching appears in the menu and the class opens with locations shown by id, since room numbers are the answers | `GET /me/invitations`, `POST .../accept` | A26 | #484, #466 |

### Act 4, slide 8 (Eddy, video): content manager, as `teacher@demo.co`

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| C1 | Coverage | Playable locations per level; COM 312/316 have no recording | `GET /content/coverage` | R3, R6 | #285, #295 |
| C2 | Audio reports | The reports by clip (S8 among them); Resolve one | `GET /content/audio-reports`, `POST .../resolve` | A29 | #583, #584 |
| C3 | Location | Edit a location's accepted answers; upload a recording | `PUT /content/locations/{id}`, `POST .../audio` | R3 | #223, #226, #292 |
| C4 | Import | Locations CSV with "Check only", then a clue zip | `POST /content/import/...` | R3 | #287, #301, #303 |

### Act 5, slide 9 (Kaedyn, video): admin, as `admin@demo.co`

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| D1 | New teacher | Staff page: create one; the set-password email in Mailpit; give or remove content rights | `POST /admin/staff` | A27 | #439, #504 |
| D2 | Account support | Accounts page: find a student by clicking their row; change the email, send a password reset | `GET /admin/users`, `PATCH`, `.../reset-link` | A27 | #505 |
| D3 | Class transfer | Staff page: choose teacher, Classes and transfer, give "JAPN 101 Demo" to the teacher made in D1 | `POST /admin/classes/{id}/transfer` | A27 | #506 |
| D4 | Privacy and reports | Accounts page: pick the teacher to see their classes, pick a class to list its owner, TAs and students (sorted in that order), tick some or all and download them; open a student's Details (classes, games, points, badges as tables, full JSON copy for a privacy request); on Staff, deactivate a teacher | `.../export`, `.../deactivate` | A21, A27 | #458, #459, #445 |

## 3. Spec rules the page keeps

- The clue is audio only and never shown as text. Stage 1 guidance is voice only: no direction, distance, colour or text hint; feedback plays only when the API returns `speak: true`.
- Audio starts from a tap; clips go through one queue so they never overlap; Replay works at any time, and an expired link is fetched again.
- The photo comes from a live in-app camera (`getUserMedia`), no gallery or file picker; resized to at most 1600 px JPEG before upload.
- Shuffle, Reset and Quit ask for confirmation; permission prompts and errors are bilingual (Japanese first). Login, registration, join and the report dialog are in English.
- Report audio problem covers the clip that played last: the current clue, or the feedback phrase by its code. A second report of the same clip the same day gets 409 ALREADY_REPORTED.

Left out of the page: Idempotency-Key retries on photo uploads (the page sends one key per photo), and the jobs (expire-sessions, purge-media, send-emails), which run in the scheduler container.

## 4. Before recording

1. Start clean: `docker compose down -v`, `docker compose up -d --build`, and wait until `docker compose ps -a demo-games` shows `Exited (0)` (about 9 minutes). After a rehearsal, start clean again so `student@demo.co` is in no class and `ta@demo.co` has no answered invitation.
2. For the phone, start the tunnel and allow location and camera once; take one photo first (the first OCR read takes about 15 s).
3. Keep Mailpit (http://localhost:8025) open for the admin part.

## 5. Making the image file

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

## 6. Photo module contract

```js
takePhoto({ gameId, api, audio, container, attemptsLeft }) -> Promise<PhotoResponse>
```

- `container`: the module renders the camera and results inside it; the game screen clears it afterwards.
- Upload with `api.upload(`/games/${gameId}/verification/photo`, formData)`, field `photo`. `api` adds the token.
- Show each result (`match` / `unclear` / `no_match`), play `response.feedback` (a list of `{code, audio_url}`) with `audio.playAll(...)`, and show `attempts_remaining`.
- While `location_result` is null, the location is still open: let the student retake.
- Resolve with the last response once `location_result` isn't null; the game screen then goes to `next`, or to the reward screen when `next` is null.
- Let API errors throw; the game screen shows them.
