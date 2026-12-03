# Presentation demo plan (Dec 2026)

This replaces the Nov 19 client demo plan (`git show 9df5515:src/frontend/demo/PLAN.md`). The page is the same one, on today's `main`, with the screens the backend has gained since. Items marked **TBD** are still open.

## 1. Goal and rules

- A recorded demo of about 5 minutes, played while we talk. It shows a student playing and a teacher reading the results, on the real backend.
- The page shows only what `main` does. Backend features without a screen go on slides after the demo (section 6); nothing is faked.
- Backend: `main`, plus the demo data loader on this branch (`src/backend/app/demo_data.py`). Frontend: `src/frontend/demo/`. The branch `demo/presentation` is never merged into `main`.

## 2. Setup

- Start everything with the README's "Quick start": the accounts, the five locations with their recordings, and "JAPN 101 Demo" with ten classmates who have played load on their own.
- Accounts (password `Demo1234`): `teacher@demo.co` on the laptop, `student@demo.co` on the phone. The student starts outside every Japanese class, so they can join live.
- Recordings are VOICEVOX:春日部つむぎ, Japanese Basic and Advancing, so the page offers both.
- Where we record: **TBD.** On campus with the real entrances, or at home with `DEMO_ENTRANCE` set to where we stand and the room numbers printed on paper.
- Recording machine and phone: **TBD.**

## 3. Flow to record (about 5 minutes)

### Act 1: teacher (laptop, about 1 minute)

| # | Step | What the audience sees | API |
|---|---|---|---|
| T1 | My classes | "JAPN 101 Demo" with the ten classmates | `GET /teacher/classes` |
| T2 | Access code | Generate a code, large on screen; the list shows how often each code was used | `POST` and `GET /teacher/classes/{id}/access-codes` |

### Act 2: student (phone, about 3 minutes)

| # | Step | What the audience sees | API |
|---|---|---|---|
| S1 | Join a class | The button beside "Hi, student"; type the code from T2 | `POST /me/classes/join` |
| S2 | Home | Class name, level, points, streak, today's challenges, every badge (tap one for its condition) | `GET /me/profile`, `/me/engagement`, `/me/achievements` |
| S3 | Start a game | Basic, in the class | `POST /games` |
| S4 | Clue | Tap Start, then Replay once; both are counted for the teacher | `POST /games/{id}/clue-plays` |
| S5 | Stage 1 | Walk; voice feedback only; "I'm here" when close | `POST .../navigation/ping`, `.../confirm-arrival` |
| S6 | Photo | Live camera, the OCR result and the spoken feedback | `POST .../verification/photo` |
| S7 | Quit and reward | Quit after the first location; points, level and badges from the summary | `POST /games/{id}/quit`, `GET /games/{id}/summary` |
| S8 | Leaderboard and history | The class's ranking with the student in it; the game and personal statistics | `GET /classes/{id}/leaderboard`, `/me/games`, `/me/statistics` |

### Act 3: teacher (laptop, about 1 minute)

| # | Step | What the audience sees | API |
|---|---|---|---|
| T3 | Analytics | Success rate, attempts, time and average clue plays per location | `GET /teacher/classes/{id}/analytics` |
| T4 | Students | Points, clue plays, streak, difficulty hints; Remove and Restore | `GET /teacher/classes/{id}/students` |
| T5 | Clue plays | Who replayed which clue, for a date range | `GET /teacher/classes/{id}/clue-plays` |
| T6 | Export | Participation CSV | `GET /teacher/classes/{id}/participation.csv` |

Not recorded, but on the page: Profile (classes, leaving a class, Practice language, password), forgot and reset password, archiving a class (it can't be undone, so try it only on a class made for that).

## 4. Spec rules the page keeps

- The clue is audio only and never shown as text.
- Stage 1 guidance is voice only: no direction, distance, colour or text hint; the page plays feedback only when the API returns `speak: true`.
- Audio starts from a tap (Start, Next location); clips go through one queue so they never overlap; Replay works at any time, and an expired link is fetched again from current-location.
- The photo comes from a live in-app camera (`getUserMedia`) with a framing guide. No gallery upload and no file-picker fallback. The client resizes it to at most 1600 px JPEG before upload (the server refuses files over 5 MB).
- Permission prompts, errors and the Reset/Quit confirmations are bilingual: Japanese first, English underneath.
- Login, registration and join-a-class are in English.
- Large touch targets (at least 44 px).
- Report audio problem: the button next to Replay and its dialog (four reasons, an optional note, always in English) are on the game screen, so viewers can see the feature. The backend has no report endpoint yet, so Send only says that reports aren't sent in this demo; nothing is faked.

Left out of the page, although the backend has them: Idempotency-Key on photo uploads, TA invitations, the admin API (staff accounts, account support, class transfer, privacy export and anonymisation). Not on `main` yet: the streak in the game summary (#348), Basic games in one building (#434), audio problem reports.

## 5. Before recording

1. A clean start: `docker compose down -v`, `docker compose up -d --build`, and wait for `demo-games` to exit with code 0.
2. Start Vite and, for the phone, the tunnel; allow location and camera on the phone once.
3. Check that `student@demo.co` is in no Japanese class. After a rehearsal, leave the class on the Profile page, or start clean again.
4. Take one photo before recording: the first OCR read after the API starts takes about 15 s.
5. Keep a second student ready (any of `s1@demo.co` to `s10@demo.co` can leave the class on Profile and join again).

## 6. Shown on slides after the demo

Things the client didn't ask for that we designed and built on `main`. Each speaker presents their own; who presents what is **TBD**.

1. Accounts and email: verification and reset links through an outbox sent every minute with retries, refresh token rotation, change password, TA invitations by email.
2. Admin and privacy: staff accounts, deactivation, account lookup and email correction, reset links, class transfer, an audit log, `create-admin`; data export and anonymisation.
3. Fair play: no rerolling by quitting, shuffle and reset limits, idle games expire, speed flags, live camera only with an EXIF flag, rate limits and size limits.
4. Teacher and student tools: Practice mode, archive, remove and restore, code rotation, the leaderboard switch, clue-play reports, difficulty hints, personal statistics, daily challenges.
5. Reliability and content: a photo retried after a network drop is counted once (Idempotency-Key), OCR never holds a database lock, bulk imports with a dry run, only locations with all their audio are drawn, one command to start, and the component rule checked in CI.

## 7. Who does what

**TBD** once everyone has run the branch. So far: Mia, the page and the demo data; Eddy, the photo module.

## 8. Photo module contract

```js
takePhoto({ gameId, api, audio, container, attemptsLeft }) -> Promise<PhotoResponse>
```

- `container`: the module renders the camera and results inside it; the game screen clears it afterwards.
- Upload with `api.upload(`/games/${gameId}/verification/photo`, formData)`, field `photo`. `api` adds the token.
- Show each result (`match` / `unclear` / `no_match`) with an animation, play `response.feedback` (a list of `{code, audio_url}`) with `audio.playAll(...)`, and show `attempts_remaining`.
- While `location_result` is null, the location is still open: let the student retake.
- Resolve with the last response once `location_result` isn't null; the game screen then goes to `next`, or to the reward screen when `next` is null. In the demo the student quits from `next`.
- Let API errors throw; the game screen shows them.
