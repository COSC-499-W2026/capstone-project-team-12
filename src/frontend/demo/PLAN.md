# M1 deliverable demo plan (Dec 2026)

This replaces the presentation plan (`git show origin/demo/presentation:src/frontend/demo/PLAN.md`). The page is the same one on today's `main`, with the screens the backend has gained since: three difficulty levels, audio problem reports, TA invitations, the content manager pages and the admin pages. Items marked **TBD** are still open.

## 1. Rules from the milestone

- **One image file, one command to run.** We submit `lingohunt-m1.tar.gz`, one file with every image (API, page, PostgreSQL, Mailpit) built for both arm64 (Apple Silicon Macs) and amd64 (Windows). The TA loads it with `docker load` and starts everything with `docker compose up -d` (README, "Run from the image file"); no Node.js and no build needed. It must run on one Mac and one Windows machine.
- **The video shows only what `main` does.** The page calls the real API; nothing is faked. The demo data loader (`src/backend/app/demo_data.py`) and the page live on this branch only.
- **Every feature in the video is a row of the traceability matrix** (receipts B9, `logs/milestone-1-receipts.md` on the `weekly-logs` branch), with its requirement, the PR on `main` and its test. The table in section 3 gives the requirement and the PRs for each step, so the matrix can copy them.
- **Receipts are backend only.** The page is a demo and isn't merged into `main`, so it has no frontend receipts.
- **Video at most 10 minutes**, shared with the client: slides presented aloud with the demo clips inside them (section 3).

## 2. Setup

- Start with the README's "Build from source" (or "Run from the image file"). Everything below loads on its own.
- Accounts (password `Demo1234`): `teacher@demo.co` (owner of the class, with content rights), `ta@demo.co` (a student in no class, invited as TA live: TAs are usually students), `admin@demo.co`, `student@demo.co` (in no class, joins live) and the classmates `s1@demo.co` to `s10@demo.co`.
- Content: Basic has 11 locations (SCI 125-129, SCI 133-136, SCI 142, LIB 312); Basic draws from one building, so a game gets five of the ten in Science and shuffle has spares. Advancing and Challenging have five each (SCI 125, 129, 133, 136, LIB 312). COM 312 and COM 316 have no recordings, so the coverage report shows them as not playable. Recordings: VOICEVOX:春日部つむぎ.
- Class "JAPN 101 Demo": the ten classmates have each played one game (eight Basic, one Advancing, one Challenging), and three reported an audio problem.
- Where we record: **TBD** (campus with the real entrances, or at home with `DEMO_ENTRANCE`). Recording machine and phone: **TBD**.

## 3. The video: slides with demo clips (at most 10 minutes)

Like the presentation, the video is the slide deck presented aloud, and the demo plays as short screen recordings inside the slides. Each of us presents the part we built (section 7), and talks over the clip of it while it plays. That leaves room for two slides on what we built beyond the scope. The client watches it, so the slides say what the app does for students, teachers and the department, not how it is coded. The deck is a copy of the presentation deck: [M1 Deliverable Slides (Team 12)](https://docs.google.com/presentation/d/17MqBt2VmDRK3JhfbvOLQLAIWIYhegqegtDeSgoIiUFM/edit), made by Mia on Dec 12; the presentation deck itself is unchanged. Slides 4, 5, 7, 8 and 9 hold a title and room for the clip: each speaker inserts their clip there (Insert > Video > Google Drive). Slides 6 and 10 hold boxes for the screenshots of what the clips leave out; slide 6 may also hold a short clip.

From the presentation deck: keep Why LingoHunt and How a game works; rewrite Beyond scope (two slides) and What's next in plain words; replace Architecture and "Let tools enforce the rules" with one plain slide (row 13); Contents and the template's sample slides are gone. How we worked stays at the end as a skipped slide, so it is not in this video (it belongs to the final presentation).

| # | Slide | What it says or shows | Speaker | Time |
|---|---|---|---|---|
| 1 | Title | LingoHunt, Team 12, the four names | Kaedyn | 0:10 |
| 2 | Why LingoHunt? | Listening, locating, learning: audio-only clues, walking the campus, teachers see what is hard | Kaedyn | 0:25 |
| 3 | How a game works | Listen, walk, arrive, snap, score | Kaedyn | 0:25 |
| 4 | Clip A: a teacher sets up a class | Act 1 below | Fabiha | 0:45 |
| 5 | Clip B: a student plays | Act 2 below, the photo check included | Eddy | 2:15 |
| 6 | Student: more in the game (screenshots&Clip) | What clip B doesn't show: pause and resume, Advancing and Challenging, Practice mode, Profile (switch or leave a class), forgot password, resend verification | Mia | 0:45 |
| 7 | Clip C: the teacher reads the results | Act 3 below | Fabiha | 1:00 |
| 8 | Clip D: keeping the content right | Act 4 below | Eddy | 0:50 |
| 9 | Clip E: running the system | Act 5 below | Kaedyn | 0:45 |
| 10 | Admin: more tools (screenshots) | What clip E doesn't show: delete (anonymise) an account, give and remove content rights | Kaedyn | 0:20 |
| 11 | Beyond scope: fair and reliable | Mia: no rerolling (quitting or shuffling can't swap a hard place for an easy one), fair limits (two shuffles a game, a few restarts a day), idle games close by themselves. Eddy: live camera only, a photo sent twice counts once, students flag bad audio (A29). A screenshot as evidence for each point | Mia, Eddy | 0:30 |
| 12 | Beyond scope: staff tools and privacy | Kaedyn: TAs, often students (A26); admin: teacher accounts, class transfer, audit log (A27); privacy: export or delete a student's data (A21). Fabiha: classes (Practice mode, archive, new codes); reports for Excel; content: edit locations, clues and audio (A20). A screenshot as evidence for each point | Kaedyn, Fabiha | 0:30 |
| 13 | Built to last | In plain words: five parts, each does one job, so one part is safe to change; about 1,400 automatic tests run before any change goes in; one command starts it on a Mac or a Windows computer; load tests show where it slows, and the photo check gets its own worker | Mia | 0:30 |
| 14 | What's next | 50 at once: a whole class playing together; on campus: run on the UBCO server; real apps: student, teacher and admin apps | Mia | 0:15 |
| 15 | Thanks | Repository link | Mia | 0:05 |

Each slide's speaker notes keep the presentation's text and add an "M1 video update" part: the speaker, what to insert (clip or screenshots), the steps and a short script. The screenshots for slides 6, 10, 11 and 12 are listed in the notes.

The clips add up to about 5:35 and the slides to about 3:55, so about 9:30, leaving 0:30 for the changes between speakers. Record each act as its own clip, trim the waiting (GPS, the photo check) and speed it up rather than cut a step: every step below is a row of the traceability matrix.

Req: the requirement in the spec's table (R1-R12); features beyond it are named by their item (A-number). PRs: the main ones on `main`; the matrix adds the test files.

### Act 1 (clip A, Fabiha): teacher (laptop, about 0:45)

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| T1 | My classes | "JAPN 101 Demo" | `GET /teacher/classes` | R9 | #222, #262 |
| T2 | Access code | Generate a code, large on screen, with its use count | `POST`/`GET /teacher/classes/{id}/access-codes` | R9 | #263, #425 |
| T3 | Invite a TA | Invite `ta@demo.co`; status and expiry | `POST /teacher/classes/{id}/staff` | A26 | #481, #482 |

### Act 2 (clip B, Eddy): student (phone, about 2:15)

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

Not in clip B, shown as screenshots and a short clip on slide 6 (Mia): pause and resume, Advancing and Challenging games, Practice mode, the profile (switch class, leave, Practice language, password), forgot password and resend verification.

### Act 3 (clip C, Fabiha): teacher (laptop, about 1:00)

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| T4 | Analytics | Success rate, attempts, time, clue plays per location | `GET /teacher/classes/{id}/analytics` | R9 | #367, #447 |
| T5 | Students | Points, clue plays, streak, difficulty hints; Remove and Restore | `GET /teacher/classes/{id}/students` | R9 | #370, #422, #543 |
| T6 | Clue plays and participation | Who replayed which clue, and the participation table; each with chosen columns, downloaded for Excel | `.../clue-plays`, `.../participation.csv` | R9 | #448, #501 |
| T7 | TA accepts | `ta@demo.co` (a student) accepts on Home; Teaching appears in the menu and the class opens with locations shown by id, since room numbers are the answers | `GET /me/invitations`, `POST .../accept` | A26 | #484, #466 |

### Act 4 (clip D, Eddy): content manager (laptop, about 0:50, as `teacher@demo.co`)

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| C1 | Coverage | Playable locations per level; COM 312/316 have no recording | `GET /content/coverage` | R3, R6 | #285, #295 |
| C2 | Audio reports | The reports by clip (S8 among them); Resolve one | `GET /content/audio-reports`, `POST .../resolve` | A29 | #583, #584 |
| C3 | Location | Edit a location's accepted answers; upload a recording | `PUT /content/locations/{id}`, `POST .../audio` | R3 | #223, #226, #292 |
| C4 | Import | Locations CSV with "Check only", then a clue zip | `POST /content/import/...` | R3 | #287, #301, #303 |

### Act 5 (clip E, Kaedyn): admin (laptop, about 0:45, as `admin@demo.co`)

| # | Step | What the audience sees | API | Req | PRs |
|---|---|---|---|---|---|
| D1 | New teacher | Staff page: create one; the set-password email in Mailpit; give or remove content rights | `POST /admin/staff` | A27 | #439, #504 |
| D2 | Account support | Accounts page: find a student by clicking their row; change the email, send a password reset | `GET /admin/users`, `PATCH`, `.../reset-link` | A27 | #505 |
| D3 | Class transfer | Staff page: choose teacher, Classes and transfer, give "JAPN 101 Demo" to the teacher made in D1 | `POST /admin/classes/{id}/transfer` | A27 | #506 |
| D4 | Privacy and reports | Accounts page: pick the teacher to see their classes, pick a class to list its owner, TAs and students (sorted in that order), tick some or all and download them; open a student's Details (classes, games, points, badges as tables, full JSON copy for a privacy request); on Staff, deactivate a teacher | `.../export`, `.../deactivate` | A21, A27 | #458, #459, #445 |

Not recorded, shown as screenshots on slide 10 (Kaedyn): delete (anonymise) an account, content rights on and off.

## 4. Spec rules the page keeps

- The clue is audio only and never shown as text. Stage 1 guidance is voice only: no direction, distance, colour or text hint; feedback plays only when the API returns `speak: true`.
- Audio starts from a tap; clips go through one queue so they never overlap; Replay works at any time, and an expired link is fetched again.
- The photo comes from a live in-app camera (`getUserMedia`), no gallery or file picker; resized to at most 1600 px JPEG before upload.
- Shuffle, Reset and Quit ask for confirmation; permission prompts and errors are bilingual (Japanese first). Login, registration, join and the report dialog are in English.
- Report audio problem covers the clip that played last: the current clue, or the feedback phrase by its code. A second report of the same clip the same day gets 409 ALREADY_REPORTED.

Left out of the page: Idempotency-Key retries on photo uploads (the page sends one key per photo), and the jobs (expire-sessions, purge-media, send-emails), which run in the scheduler container.

## 5. Before recording

Two steps: first the five demo clips (screen recordings of the page), then the video itself, recorded on Zoom **Sunday Dec 13 at 6 pm (tentative)**: one of us shares the deck, each of us presents their slides, and the clips play inside it. The clips have to be finished and placed in the deck before Sunday. Zoom records the shared screen and the voices; check that "Optimize for video clip" is on when sharing, so the clips don't stutter, and that the computer's sound is shared.

For each clip:

1. A clean start: `docker compose down -v`, `docker compose up -d --build`, and wait until `docker compose ps -a demo-games` shows `Exited (0)` (about 9 minutes: every classmate's photo goes through OCR). Start this at least 12 minutes before recording.
2. For the phone, start the tunnel and allow location and camera once.
3. `student@demo.co` must be in no Japanese class, and `ta@demo.co` must have no answered invitation: after a rehearsal, start clean again (step 1).
4. Take one photo before recording: the first OCR read after the API starts takes about 15 s.
5. Keep Mailpit (http://localhost:8025) open in a tab for D1 and D2.

## 6. Submission checklist

- [ ] `lingohunt-m1.tar.gz` is made from the final commit ("Making the image file" below).
- [ ] On one Mac and one Windows machine with none of our images, the README's "Run from the image file" works, and `docker compose up -d` builds and pulls nothing (#17).
- [ ] The image file is uploaded where the TA can download it, and its link is in the submission.
- [ ] Every step recorded in the video is in the traceability matrix with its PRs and tests (B9, owner Eddy).
- [ ] The clips (A to E) are recorded and placed in the deck before the Zoom recording (Sunday Dec 13, 6 pm, tentative).
- [ ] The video is at most 10 minutes and shows only steps from section 3.
- [ ] Receipts say the frontend is a demo, not merged into `main`.
- [ ] Rubric checked item by item and submitted before the deadline (#38).

### Making the image file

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

## 7. Who does what

Each of us presents the slides and clips of the part we built on `main` (proposed from the commit history; the team confirms):

| Speaker | Built on `main` | Slides | Clip to record | About |
|---|---|---|---|---|
| Mia | the game (sessions, shuffle, reset, quit, GPS), the architecture rules and CI | 6 (screenshots and a short clip), 11 (first three points), 13, 14, 15 | B (student, phone; Eddy speaks over it) | 1:50 |
| Fabiha | engagement: classes, access codes, analytics, leaderboard, participation, points and badges | 4, 7, 12 (right column) | A and C (teacher, laptop) | 2:00 |
| Eddy | the photo check (OCR) and the content tools | 5 (all of clip B), 8, 11 (last three points) | D (content manager, laptop) | 3:20 |
| Kaedyn | accounts, sign-in, email links, the admin tools and privacy; opens the video | 1, 2, 3, 9, 10, 12 (left column) | E (admin, laptop) | 2:20 |

Together 9:30 (Mia 1:50, Fabiha 2:00, Eddy 3:20, Kaedyn 2:20).

Still to assign: who shares the screen and keeps the Zoom recording on Sunday. So far: Mia, the page, the demo data and the deck ([M1 Deliverable Slides (Team 12)](https://docs.google.com/presentation/d/17MqBt2VmDRK3JhfbvOLQLAIWIYhegqegtDeSgoIiUFM/edit)); Eddy, the photo module and the traceability matrix; each speaker records their clip and puts it on their slide.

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
