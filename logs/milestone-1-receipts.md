# Milestone 1 Receipts (Team 12)

> **Frontend:** Our current frontend is a demo only and is not merged into `main`. There are no Frontend receipts for this milestone. All receipts below are Data Modeling and Integrity plus Backend.

## Who writes what

Owners write their section and make it read as one voice: keep only the 2–3 strongest risks. Contributors fill only their own rows. **Mia does the final review of the whole document after everything is in.**

| Section | Owner | Contributors |
|---|---|---|
| D0 + D1 Data model | Fabiha | everyone (own store) |
| D2 Input validation, D3 Security sanitization | Eddy | — |
| D4 Privacy, D5 Encryption, D6 Access control | Kaedyn | — |
| B1 Pattern, B7 Level 1 DFD, B8 API, B10 Coverage | Mia | — |
| B2 Architecture diagram | Mia | — |
| B3 Database | Fabiha | everyone (own component) |
| B4 Sync/async | Eddy | — |
| B5 State | Kaedyn | Mia (game state) |
| B6 Level 0 DFD | Fabiha | — |
| B9 Traceability | Eddy | everyone (own requirements) |

## How to write each receipt (read once)

- Replace every **[TODO]** (search "TODO"). Keep the professor's wording. 1–2 sentences per TODO.
- Tag every claim, then cite **one** file, PR or run:

  | Tag | Meaning | Example |
  |---|---|---|
  | **[O]** observed | seen in code, a test or a run | `[O] src/backend/app/game/photo.py` |
  | **[I]** inferred | concluded from evidence, not measured | `[I] from tests/backend/test_ocr_queue.py` |
  | **[A]** assumed | not verified yet | `[A] UBCO server has 1 CPU` |
  | **[G]** generated | AI-drafted, not yet checked by us | change to O/I/A once checked |

- Every risk names **2 scenarios** (normal use + one edge case, e.g. a whole class plays at once, a request fails halfway).
- Name the SE principle only when it is exact (coupling, cohesion, single responsibility, least privilege, defence in depth, idempotency).
- At the end of each section, list the PRs you cited with their full titles in one small line: `<sub>**PRs cited:** [#123](link) full title · …</sub>`.
- Only the professor's sentences go in. No extra tables or **Limitation:** lines. Cite file paths, not screenshots. The only screenshot is coverage (B10).
- Pre-filled names below are copied from `main` (README, `app/models/`, `.github/workflows/ci.yml`), so they are **[O]**.

---

# Data Modeling and Integrity

## D0. Our data models (grouped by DFD data store)

> 👤 **Owner:** Fabiha · **Contributors:** everyone checks the rows for their own store

| Store | Tables / files (`src/backend/app/models/`) | Owner component |
|---|---|---|
| D1 Users & Auth | `users`, `refresh_tokens`, `email_tokens`, `admin_audit_log` (the last two confirmed in D1: the 1.0 Level 2 DFD writes email tokens in flows 13 and 25 and audit entries in flows 29, 34, 45 and 59 to D1 **[O]** `docs/architecture/dfd_level2_manage_accounts.svg`) | 1.0 accounts |
| D2 Email Outbox | `email_outbox` | 1.0 accounts |
| D3 Classes & TAs | `classes`, `access_codes`, `class_enrollments`, `class_staff`, `class_staff_invitations` | 4.0 engagement / 1.0 accounts |
| D4 Content | `locations`, `clues`, `audio_assets`, `feedback_audio`, `audio_reports` | 5.0 content |
| D5 Game Sessions | `game_sessions`, `session_locations` | 2.0 game |
| D6 Photo Attempts | `photo_attempts` | 3.0 verification |
| D7 Points & Engagement | `points_ledger`, `user_stats`, `user_language_stats`, `achievements`, `user_achievements`, `daily_challenges` | 4.0 engagement |
| D8 Media Storage | files on the media volume: clue audio, feedback audio, sign photos | 3.0 / 5.0 |

Enums for states and categories: `models/enums.py`. Migrations: `src/backend/alembic/versions/`.

## D1. Data model

> 👤 **Owner:** Fabiha · **Contributors:** everyone writes the sentence for their own store

This data **D1 Users & Auth** is modeled as **relational tables in PostgreSQL: one `users` row per account (`role` checked against `UserRole`, `can_manage_content` flag), with child tables `refresh_tokens` (hash, `family_id`, `replaced_by`), `email_tokens` (hash, purpose, expiry) and `admin_audit_log` (JSONB `details`)** because **every token, emailed link and audit entry belongs to one account, so foreign keys and unique indexes (lowercase `email`, `lower(username)`, `token_hash`) let PostgreSQL itself refuse duplicates and orphans, and one sign-in is revoked by updating its token family** **[O]** `models/accounts.py`. We considered alternative models such as **one table per role (students, teachers, admins), rejected because tokens and audit entries would each need a foreign key to three tables and a TA can be a student or a teacher; and refresh tokens kept only on the client, rejected because they must be revocable** **[I]** from `models/accounts.py`.
*(One sentence per store, D1–D8.)*

This data D5 Game Sessions is modeled as **two relational tables**: one `game_sessions` row per game (state, current position, difficulty, language, score) and one live `session_locations` row per position (a shuffle keeps the replaced row as `skipped`), each with the location's status, attempts, last GPS position and a **snapshot of the location's content** (accepted answers, entrance points, radius, clue audio) copied when it is drawn **[O]** `models/game.py`. We chose this because a game is a fixed list of 5 locations that each move through the same stages, so one row per location lets CHECK constraints check every stage, and the snapshot keeps a running game the same even if a content manager edits the location mid-game **[O]** `tests/backend/test_content_eligibility.py`. We considered alternative models such as one JSON column holding the whole game, rejected because PostgreSQL could not then enforce one live row per position or check each status against its timestamps, and reading the live `locations` row, rejected because an edit would change the answer of games already in progress **[I]** from `models/game.py`.

## D2. Input validation

> 👤 **Owner:** Eddy

This data **[TODO: name]** uses the input validation to ensure it adheres to **[TODO: indicate pattern]**.

*Reference only: write the professor's sentences above, then delete this table before submitting.*

| Data | Pattern enforced | Where (file) | Test |
|---|---|---|---|
| **[TODO: e.g. sign photo upload]** | **[TODO]** | `services/uploads.py` / `api/body_limit.py` | **[TODO]** |
| **[TODO: e.g. register / login body]** | **[TODO]** | `api/v1/schemas.py` | **[TODO]** |
| **[TODO: e.g. bulk location / audio import]** | **[TODO]** | `content/schemas.py`, `content/location_import.py` | **[TODO]** |

## D3. Security-based sanitization

> 👤 **Owner:** Eddy

This data **[TODO: name]** may be vulnerable to **[TODO: security issue]**. Therefore, it uses a security-based sanitization by **[TODO: method]**. We considered alternative security solutions such as **[TODO: why not]**.

*Reference only (delete before submitting):* Candidates: sign photos (`verification/images.py` re-encodes uploads), media URLs (`services/storage.py` HMAC-signed links), login/sign-up (`api/rate_limit.py`).

## D4. Privacy-based sanitization

> 👤 **Owner:** Kaedyn

This data **a student's personal data once an admin deletes their account: email and username (D1), the last GPS position at each location (D5), and sign photos with their OCR text (D6, D8)** may be vulnerable to **re-identification, because the student's games, points and enrolments are kept for class statistics and stay visible to teachers** **[I]** from `tests/backend/test_admin_user_delete_api.py`. Therefore, it uses a privacy-based sanitization by **anonymising the account in one transaction: the email becomes `deleted-<id>@deleted.invalid` and the username `deleted-user-…`, the password hash is cleared, refresh tokens are revoked, email tokens and outbox rows are deleted, GPS positions are cleared and photos are deleted** **[O]** `accounts/anonymise.py`; **the daily `purge-media` job also deletes every photo after 90 days and clears stored responses 24 h after their location finished** **[O]** #563. We considered alternative privacy solutions such as **hard-deleting the user row, rejected because it would remove the student's results and change class totals, leaderboards and past exports** **[I]** from #460, **and only deactivating the account, rejected because the email, username, positions and photos would still identify the student** **[I]** from `accounts/staff.py`.

*Reference only (delete before submitting):* Candidates: deleted accounts (`accounts/anonymise.py`), photos after 90 days and stored responses after 24 h (`verification/purge.py`, `purge-media` job), personal export (`accounts/export.py`).

<sub>**PRs cited:** [#460](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/460) feat: Account anonymization (A21 p3) · [#563](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/563) feat: purge-media deletes old sign photos and clears old responses (#94)</sub>

**Limitation:** on `main`, audio problem reports are not anonymised: deleting an account leaves the student's `audio_reports` rows unchanged, including the optional free-text `note` (up to 200 characters in the student's own words) **[O]** `accounts/anonymise.py`, which content managers can still read, so anything identifying in a note outlives the deletion **[O]** `api/v1/audio_reports.py`.

## D5. Encryption

> 👤 **Owner:** Kaedyn

This data **passwords (`users.password_hash`) and refresh tokens (`refresh_tokens.token_hash`) in D1** stores sensitive information and uses the encryption method **one-way hashing, not reversible encryption: bcrypt with a random salt and cost 12 for passwords** **[O]** `accounts/password.py` **and SHA-256 of a 32-byte random token for refresh tokens, so the raw token is never saved** **[O]** #254. We considered alternative encryption methods such as **reversible encryption (e.g. AES with a server key), rejected because the server only compares secrets and never needs them back, so one leaked key would expose every password** **[I]** from `accounts/password.py`, **and plain SHA-256 for passwords, rejected because it is fast to brute-force, unlike bcrypt's cost factor (a fast hash is safe for refresh tokens only because they are 256 random bits)** **[I]** from `accounts/tokens.py`.

*Reference only: write the professor's sentences above, then delete this table before submitting.*

| Data | Protection on `main` | File |
|---|---|---|
| Passwords | bcrypt salted hash (one-way, **not** encryption) | `accounts/password.py` |
| Refresh tokens | SHA-256 hash stored, raw token never saved | `accounts/tokens.py` |
| Access tokens | JWT signed with HS256 (tamper-proof, **not** encrypted) | `accounts/tokens.py` |
| Media links | HMAC-SHA256 signature + expiry | `services/storage.py` |
| Email in transit | STARTTLS required outside dev when SMTP login is set | `config.py` |

<sub>**PRs cited:** [#254](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/254) feat: Sign-in (A2 part 1)</sub>

**Limitation:** no reversible or at-rest encryption on `main`; HTTPS depends on deployment. Confirmed: no encryption library or `pgcrypto` is used, so PostgreSQL and the media volume store data unencrypted **[O]** `src/backend/pyproject.toml`; the api serves plain HTTP on port 8000, so HTTPS needs a TLS reverse proxy at deployment **[O]** `docker-compose.yml`.

## D6. Access control

> 👤 **Owner:** Kaedyn

The data **class analytics and student progress (the D5 game sessions and D7 points of a class's students)** has access controls that restrict **read (analytics, student progress, clue plays, participation CSV)** privileges to the user group **staff of that class only: its owner and TAs (`ClassStaffRole`), checked per class by `require_class_role`** **[O]** #180; **changes to the class (name, leaderboard setting, archive, removing or restoring students) are owner-only** **[O]** `api/v1/classes.py`. We considered alternative privileges such as **a global teacher or TA role that reads every class, rejected under least privilege: a TA can be a student account and must only see the class they assist, so a role in one class gives nothing in another** **[I]** from `tests/backend/test_role_access.py`.

*Reference only (delete before submitting):* Roles: `UserRole`, `ClassStaffRole` in `models/enums.py`. Evidence: `tests/backend/test_authorization_table.py` (every route vs the spec's Authorization table), `tests/backend/test_role_access.py`.

<sub>**PRs cited:** [#180](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/180) feat: (A4) Role-based access dependencies (part 1)</sub>

**Limitation (Data section):** the admin export still returns an empty `photos` list although sign photos are now stored until purged, so an export misses data the spec says it includes **[O]** `accounts/export.py`.

---

# Backend

## B1. Architectural pattern

> 👤 **Owner:** Mia

The system uses a **modular monolith**. We deploy one FastAPI app, but the code is split into five modules that match our Level 1 DFD: `accounts`, `game`, `verification`, `engagement` and `content` **[O]** `utils/dep_graph.py`. A second container runs the same image on a schedule for our three timed jobs: sending emails, ending idle games and purging old photos **[O]** `src/backend/crontab`. We chose this because most game actions change several modules at once. When a photo matches, the result in `verification`, the next location in `game` and the points in `engagement` are saved in one database transaction **[O]** `game/photo.py`. Benefits for using this pattern include one Docker image for both the API and the scheduler, and each of us owns a module and can change it without breaking the others' code. Possible risks include modules reaching into each other's code, and a request that saves only half of its changes.

To mitigate **modules reaching into each other** (a new route needs another module's data, or two modules start importing each other), we implemented **a rule that a module only calls another through its `interface.py`**, checked by `dep_graph.py --check` on every PR **[O]** #568. The same script draws the module dependency graph, which CI publishes next to the API reference on our docs site, https://cosc499-team12.netlify.app **[O]** `.github/workflows/pages.yml`. The check does not cover routes yet; when we found routes importing `game` internals, we moved them behind the interface **[O]** [#464](https://github.com/COSC-499-W2026/capstone-project-team-12/issues/464), #596.
We considered alternative solutions such as microservices, rejected because one photo upload would need three network calls and the result and the points could no longer be saved in one transaction **[I]** from `game/photo.py`. If photo verification ever needs to scale on its own, we can move it into its own service, since it never imports `game` **[O]** `game/photo.py`.

To mitigate **half-saved requests** (a photo matches and the points are saved, or the request fails between those two writes), we implemented **a rule that only the API layer commits**. Modules only flush, so any failure rolls back the whole request **[O]** `utils/dep_graph.py` (rule 8).
We considered alternative solutions such as letting each module commit its own work, rejected because a failure after the first commit would leave the game and the points out of step **[I]** from `game/photo.py`.

<sub>**PRs cited:** [#568](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/568) ci: check module cycles and service commits, refactor label, no merges in stacked PRs · [#596](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/596) refactor: games.py and game_responses.py import game only through its interface (#521) · [#375](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/375) ci: deploy the docs site to Netlify instead of GitHub Pages</sub>

## B2. System architecture diagram

> 👤 **Owner:** Mia

The system architecture diagram consists of the following major components **[O]** `README.md`, `docker-compose.yml`:
- **Routers (`/api/v1`)**: check the token and the request body, call one module, commit once and return JSON or the standard error.
- **1.0 Accounts**: sign-up, login and tokens, email verification and password reset, profiles, staff and TA accounts, privacy export and anonymisation.
- **2.0 Game**: start a game and draw its 5 locations, serve clues, GPS feedback and arrival, pause, resume, quit, reset and shuffle, game history and summary.
- **3.0 Verification**: check a sign photo, queue it for OCR, read the room number and decide match, unclear or no match; purge old photos.
- **4.0 Engagement**: classes and access codes, points, streaks, badges and daily challenges, the leaderboard, and teacher analytics and exports.
- **5.0 Content**: locations and their entrance points, clue text and audio, bulk imports and the coverage report.
- **Shared core** (`models`, `services`, `config`, `errors`): the tables, settings, error format and services every module needs, such as storage, email, rate limits and row locks.
- **PostgreSQL 16** for D1–D7 and a **media volume** for D8, where audio and photos are served through signed links.
- **Scheduler container**: the same image running `send-emails` every minute, `expire-sessions` every 5 minutes and `purge-media` daily; emails go out through an SMTP provider (Mailpit in Docker).

This structure has **low coupling** because a module only reaches another through its `interface.py`, and CI fails the PR if it doesn't **[O]** `utils/dep_graph.py`. For example, `game` draws locations through `content.interface`, scores through `engagement.interface` and reads photos through `verification.interface`, while `verification` never imports `game` **[O]** `game/photo.py`. The shared core never imports a module or a router (rule 3), so a change in one module cannot reach the others through it **[O]** `utils/dep_graph.py`. The check did not cover the routers at first; we caught this and track it in [#464](https://github.com/COSC-499-W2026/capstone-project-team-12/issues/464): the `game`, `verification` and `engagement` routes now go only through their interfaces **[O]** #596, the `accounts` and `content` routes are next ([#525](https://github.com/COSC-499-W2026/capstone-project-team-12/issues/525), [#524](https://github.com/COSC-499-W2026/capstone-project-team-12/issues/524)), and then [#526](https://github.com/COSC-499-W2026/capstone-project-team-12/issues/526) adds a CI rule so such an import fails the build.

This structure has **high cohesion** because each module owns one Level 1 DFD process and its own data stores, e.g. `game` owns D5 and `verification` owns D6, with one file per action, e.g. `game/start.py`, `arrival.py`, `photo.py`, `control.py` **[O]** `src/backend/app/game/`. The routers keep only HTTP and the transaction, so no game rule is decided in a route **[O]** #470.

This design is **scalable** because adding a building or new clues is a data import through `content`, not a code change **[O]** `content/location_import.py`, and the CPU-heavy OCR already sits behind `verification.interface`, so it can move to its own service without touching `game` **[I]** from #495.

![System architecture](../docs/architecture/system_architecture.svg)

<sub>**PRs cited:** [#470](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/470) refactor: end class games from the game interface and keep the class routes thin (#457) · [#495](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/495) feat: add the OCR queue: 2 reads at once, OCR_BUSY when 10 wait (A10) · [#596](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/596) refactor: games.py and game_responses.py import game only through its interface (#521)</sub>

## B3. Database

> 👤 **Owner:** Fabiha · **Contributors:** everyone adds the risks for their own component

The system uses **[TODO: type of database]** database because **[TODO: data type, relationships, deployment, compliance]**. This method is done by **[TODO: steps]**. Benefits for using this approach include **[TODO]**. Possible risks include **[TODO]**.

To mitigate **[TODO: risk]**, we implemented **[TODO: solution]**.
We considered alternative solutions such as **[TODO: why not]**.

To mitigate **duplicate accounts in 1.0 Accounts: a whole class signs up in the same lab minute (normal use), or two sign-ups race with `Mia@…` and `mia@…` (edge case)**, we implemented **database constraints, not only a check in Python: `email` is unique and must be lowercase (`CHECK email = lower(email)`), the `uq_users_username_lower` index makes usernames unique in any case, and `taken_as_409` turns the losing insert into 409 `EMAIL_TAKEN` or `USERNAME_TAKEN`** **[O]** `tests/backend/test_insert_user.py`.
We considered alternative solutions such as **a check-then-insert in the service alone, rejected because two requests can both pass the check before either commits** **[I]** from `accounts/register.py`.

To mitigate **an admin change saved without its audit entry, or only half applied: an admin deactivates a teacher, which also revokes their tokens (normal use), or a request fails halfway through an anonymisation (edge case)**, we implemented **one transaction per admin request: the accounts services and `services/audit.py` only flush, and the admin route commits the change and its audit entry together, so a refused or failed request rolls back and records nothing** **[O]** `tests/backend/test_admin_user_delete_api.py`.
We considered alternative solutions such as **writing the audit log to a log file or in its own transaction, rejected because a crash between the two writes would leave a change with no record, or a record of a change that never happened** **[I]** from `services/audit.py`.
*(Repeat for additional risks mitigated.)*

To mitigate **content changing under a running game in 2.0 Game** (a content manager fixes a location's accepted answers while students are playing it, or deactivates the location), we implemented **a content snapshot in `session_locations`**: when a location is drawn, its accepted answers, entrance points, radius and clue audio are copied into the game's row, and navigation, OCR and clue playback read only that copy **[O]** `models/game.py`, `tests/backend/test_content_eligibility.py`. A deactivated location is skipped at the next action instead of breaking the game **[O]** `tests/backend/test_current_location.py`.
We considered alternative solutions such as joining to the live `locations` row on every request, rejected because an edit mid-game would change the answer a student is already looking for **[I]** from `models/game.py`.

To mitigate **a shuffle losing history in 2.0 Game** (a student shuffles twice, or shuffles after finishing some locations), we implemented **keeping the replaced row**: it is marked `skipped` with `skip_reason = shuffled`, and a partial unique index allows only one live row per position, so the replacement takes the same position **[O]** `models/game.py`, `tests/backend/test_shuffle_game.py`.
We considered alternative solutions such as deleting the replaced rows, rejected because teachers' analytics and the student's history would lose which locations were drawn **[I]**.

*Reference only (delete before submitting):* Facts [O]: PostgreSQL 16 for D1–D7, files on a media volume for D8 (`docker-compose.yml`); Alembic migrations run on api start; row locks in `services/locks.py`. Data categories: see D0.

## B4. Synchronous / asynchronous data processing

> 👤 **Owner:** Eddy

The system uses **[TODO: synchronous or asynchronous]** data processing because **[TODO]**. This method is done by **[TODO: steps]**. Benefits for using this approach include **[TODO]**. Possible risks include **[TODO]**.

To mitigate **[TODO: risk]**, we implemented **[TODO: solution]**.
We considered alternative solutions such as **[TODO: why not]**.
*(Repeat for additional risks mitigated.)*

*Reference only: write the professor's sentences above, then delete this table before submitting.*

| Work | Sync / async | How (fact [O]) | File |
|---|---|---|---|
| API requests | **[TODO]** | FastAPI routes | `api/v1/` |
| Photo OCR | **[TODO]** | queue: max 2 reads at once, 503 `OCR_BUSY` when 10 wait | `verification/ocr_queue.py` |
| Emails | **[TODO]** | outbox table, `send-emails` job every minute | `services/email.py`, `src/backend/crontab` |
| Idle sessions | **[TODO]** | `expire-sessions` every 5 min | `src/backend/crontab` |
| Old photos | **[TODO]** | `purge-media` daily | `verification/purge.py` |

## B5. State management

> 👤 **Owner:** Kaedyn · **Contributors:** Mia fills the game-state row

| State | Kept where | File |
|---|---|---|
| Game progress | D5 `game_sessions` (state, current position, last activity) and `session_locations` (status, attempts, last GPS position) | `game/sessions.py`, `game/control.py`, `game/progress.py` |
| Photo attempts and replays | D6 `photo_attempts` (status, file hash, stored response) | `verification/attempts.py` |
| Emails waiting to be sent | D2 `email_outbox` (status, attempts, next attempt time) | `services/email.py`, `services/email_sender.py` |
| Rate-limit counters and OCR queue | API process memory, reset on restart | `services/limiter.py`, `verification/ocr_queue.py` |
| Database schema version | `alembic_version` table | `src/backend/alembic/versions/` |
| Who is logged in | D1 `users` and `refresh_tokens` (hashed); the access token is kept only by the client | `accounts/tokens.py`, `accounts/interface.py` |

**1. Game progress (D5).** The system adopts a **stateless** approach to game state because a student's game must survive a closed tab, a retry and an API restart, and the scheduler container must end the same idle games the API serves.
- This method is done by every game action locking the game row (`lock_open_game`), checking its `state` and the location's `status` (pending → navigating → verifying → completed, failed or skipped), writing the new state and committing once **[O]** `game/control.py`, `game/progress.py`.
- Benefits for using this approach include resuming from the same row after anything restarts, the API and the scheduler always seeing the same game, and PostgreSQL itself refusing impossible states.
- Possible risks include two requests changing the same game at once, and games left open forever.

To mitigate **two requests changing the same game** (a student taps Start twice), we implemented **rules in PostgreSQL**: a partial unique index allows one open game per student, CHECK constraints tie each state to its timestamp, and the row lock makes the second request wait and see the first one's result **[O]** `tests/backend/test_game_schema.py`. A request that arrives after the game has moved on gets 409 `STATE_CHANGED` with the current position **[O]** `game/progress.py`.
We considered alternative solutions such as keeping the current game in API memory, rejected because a restart would lose it and the scheduler container could not see it **[I]** from `src/backend/crontab`.

To mitigate **games left open forever** (a student closes the tab and never comes back), we implemented **the `expire-sessions` job**, which ends games idle for 24 h every 5 minutes; any game action also expires its own game first if it is already idle **[O]** `tests/backend/test_expire_sessions.py`.
We considered alternative solutions such as relying on the job alone, rejected because a student could keep playing for up to 5 minutes after the game should have ended **[I]**.

**2. Photo attempts and replays (D6).** The system adopts a **stateless** approach with each attempt stored in PostgreSQL because an upload can fail halfway and the student resends it.
- This method is done by saving the attempt as `processing` before OCR, saving the result as `done` with the full response, and returning that response when the same `Idempotency-Key` comes again **[O]** `verification/attempts.py`.
- Benefits for using this approach include a retry never using a second attempt, no database lock held while OCR runs, and the same answer for a retry even after the location has finished.
- Possible risks include an attempt stuck in `processing`, and a retry that doesn't match the first upload.

To mitigate **an attempt stuck in `processing`** (we redeploy while a photo is read), we implemented **a 120 s timeout**: a run still `processing` after it is marked `error` the next time it is looked up, which frees its attempt number **[O]** `tests/backend/test_photo_attempts.py`.
We considered alternative solutions such as a cleanup job, rejected because checking at lookup frees the attempt exactly when the student needs it, with no extra job **[I]**.

To mitigate **a retry that doesn't match the first upload** (the same key with a different photo, or a second photo while the first is still being read), we implemented **checks on the stored attempt**: a different file hash gets 422 `IDEMPOTENCY_KEY_REUSED`, and a location with a photo still `processing` gets 409 `UPLOAD_IN_PROGRESS` with `Retry-After` **[O]** `verification/attempts.py`.
We considered alternative solutions such as trusting the key alone, rejected because the student would silently get the result of a different photo **[I]**.

**3. Emails waiting to be sent (D2).** The system adopts a **stateless** API with the email queue in PostgreSQL because a sign-up or password reset must not fail when SMTP is slow or down.
- This method is done by the request writing a `pending` row in its own transaction, and the `send-emails` job sending due rows every minute, retrying after 2, 4, 8 and 16 minutes and marking a row `failed` after 5 attempts **[O]** `services/email_sender.py`.
- Benefits for using this approach include an email only being sent if its request committed, no email lost while SMTP is down, and requests never waiting on SMTP.
- Possible risks include the provider being down or over its sending limit, and the same email sent twice.

To mitigate **the provider being down or over its sending limit**, we implemented **queue-wide pauses**: the whole queue waits 5 minutes when the server is down and 1 hour after a sending limit, without counting either as a failed attempt **[O]** `tests/backend/test_email_sender.py`.
We considered alternative solutions such as counting each refusal as a failure, rejected because one outage would push every waiting email to `failed` **[I]**.

To mitigate **the same email sent twice** (two job runs overlap, or the commit after a send fails), we implemented **`SKIP LOCKED` row picking**, so overlapping runs send different rows, and **the link token created in the same transaction as the send**, so if a send is repeated only the newest link works **[O]** `services/email_sender.py`.
We considered alternative solutions such as marking a row `sent` before sending, rejected because a failed send would then lose the email for good **[I]**.

**4. Rate-limit counters and the OCR queue (process memory).** The system adopts a **stateful** approach here because every request and every photo must be checked instantly, and the API runs as one process.
- This method is done by `limits` `MemoryStorage` with fixed one-minute windows, and a semaphore of 2 OCR reading slots plus up to 10 waiting places **[O]** `services/limiter.py`, `verification/ocr_queue.py`.
- Benefits for using this approach include no extra service to run, no database query per request, and no write to the database just to count.
- Possible risks include a second worker doubling every limit, losing everything on a restart, and an OCR read that never ends.

To mitigate **a second worker doubling every limit**, we implemented **one Uvicorn worker pinned in both the image and `docker-compose.yml`** **[O]** `src/backend/Dockerfile`. A restart only gives callers a fresh one-minute window, and a photo being read keeps its attempt in D6 (see 2).
We considered alternative solutions such as Redis, rejected for now because it adds a service for limits that one process already enforces **[I]**. Our next step is to move OCR into **two worker processes behind Redis**, with the API unchanged: a Redis sorted set holds the queue places (still 2 reading + 10 waiting), the API pushes the job and waits for the result until its deadline, and the rate limits move to Redis storage too. This lifts the one-process limit. This is only a first draft of the plan: it is not final, and the team has not agreed on it yet **[A]**.

To mitigate **an OCR read that never ends** (EasyOCR gets stuck on one photo), we implemented **a deadline per queue place**: waiting uploads give up with 503 `OCR_BUSY` once less than 6 s are left instead of waiting on the stuck slot, and the hung attempt is freed after 120 s **[O]** `tests/backend/test_ocr_queue.py`. The stuck slot itself only comes back when the API restarts **[O]** `verification/ocr_queue.py`.
We considered alternative solutions such as killing the reading thread, rejected because Python cannot stop a thread from outside **[I]**. With the worker plan above, a worker can time out a stuck job and restart itself, so a hung read no longer needs an API restart **[A]**.

**5. Database schema version.** The system adopts a **stateless** approach to the containers, with the version in PostgreSQL's `alembic_version` table, because teammates pull branches that add tables.
- This method is done by the api container running `alembic upgrade head` before it starts, and the scheduler starting only once the api is healthy **[O]** `docker-compose.yml`.
- Benefits for using this approach include `docker compose up` always giving the latest schema, and no manual migration step for anyone.
- Possible risks include models and migrations drifting apart, and two containers migrating at once.

To mitigate **models and migrations drifting apart**, we implemented **`alembic check` in CI**, plus a step that runs every migration down and up again **[O]** `.github/workflows/ci.yml`.
We considered alternative solutions such as `Base.metadata.create_all()`, rejected because it can't change a table that already holds data **[I]**.

To mitigate **two containers migrating at once**, we implemented **migrations in the api container only**: the scheduler runs the same image but waits for the api to be healthy and never migrates **[O]** `docker-compose.yml`.
We considered alternative solutions such as a separate one-off migrate container, rejected because with one api container it adds a step without removing a risk **[I]**.

**6. Who is logged in (D1).** The system adopts a **stateless** approach to sign-in because **a request can reach the API after a restart or redeploy, so the server must not keep sign-in sessions in memory** **[I]** from `accounts/interface.py`.
- This method is done by **(1) login issues a signed 60-minute JWT access token and a 14-day refresh token, stored hashed in D1; (2) every request sends the access token, and `get_current_user` reloads the user from D1** **[O]** `accounts/interface.py`.
- Benefits for using this approach include **no sign-in lost on a crash or redeploy, a deactivated or deleted account refused on its very next request, and each request testable on its own** **[I]** from `tests/backend/test_role_access.py`.
- Possible risks include **(a) an issued access token can't be revoked: a student logs out on a shared lab computer (normal use) or an admin deletes an account mid-game (edge case)** **[O]** `accounts/logout.py`; and **(b) two requests change the same user at once: a login runs while an admin deletes the account (edge case)** **[O]** `services/locks.py`.

To mitigate **(a) unrevocable access tokens**, we implemented **a reread of the user row on every request, which refuses a deactivated or deleted account with 403 `ACCOUNT_DISABLED`** **[O]** `tests/backend/test_role_access.py`, **and refresh-token families kept on the server that logout revokes, so that device can't get a new access token** **[O]** #323.
We considered alternative solutions such as **server-side sessions or a token denylist checked on every request, rejected because the reread already blocks disabled accounts, and a session store would bring back the per-server state this design avoids** **[I]** from `accounts/logout.py`.

To mitigate **(b) concurrent changes to the same user**, we implemented **PostgreSQL row locks taken before any check (`lock_user` / `lock_active_user`, `SELECT … FOR NO KEY UPDATE`), so the second request waits and then sees what the first one committed** **[O]** `tests/backend/test_user_lock.py`.
We considered alternative solutions such as **a lock in Python memory, rejected because it is more per-process state and does not hold across the api and scheduler containers** **[I]**.

<sub>**PRs cited:** [#323](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/323) feat: User Logout (A22)</sub>

**Limitation:** an access token still works for up to 60 min after logout **[O]** `accounts/logout.py`. Why the API runs as one process is in (4).

## B6. Level 0 DFD

> 👤 **Owner:** Fabiha

The Level 0 DFD consists of the following major components: process 0 Run Hunt Game System; external entities Student, Teacher / TA, Admin, Content Manager, Email Provider.

**[TODO: interaction of each entity with the system, 1 line each.]**

![Level 0 DFD](../docs/architecture/dfd_level0_context.svg)

## B7. Level 1 DFD

> 👤 **Owner:** Mia

The Level 1 DFD consists of the following major processes: 1.0 Manage accounts, 2.0 Run game sessions, 3.0 Verify sign photos, 4.0 Manage classes & engagement, 5.0 Manage content, plus scheduler jobs 1.5, 2.8, 3.6.

- **1.0 Manage accounts:** sign-up, login and tokens, email links, profile, TA invitations, and the admin's staff accounts and data export (D1, D2).
- **2.0 Run game sessions:** start a game, draw locations, give GPS closer/farther feedback, confirm arrival, finish locations, history and summary (D5).
- **3.0 Verify sign photos:** check and re-encode the photo, read it by OCR, decide the match, and keep each attempt for `Idempotency-Key` replays (D6, D8).
- **4.0 Manage classes & engagement:** classes, access codes and enrolments, then points, streaks, badges, daily challenges, leaderboard and class reports (D3, D7).
- **5.0 Manage content:** locations, clues and audio, bulk imports, coverage report and audio problem reports (D4, D8).
- **Scheduler:** 1.5 sends queued emails every minute, 2.8 ends idle games every 5 minutes, 3.6 deletes old sign photos daily **[O]** `src/backend/crontab`.

We trace one flow, **a student uploads a photo of the room sign** (`POST /games/{id}/verification/photo`), because one request crosses 2.0, 3.0 and 4.0 and touches D4 to D8 **[O]** `api/v1/verification.py`. The route commits twice, after steps 3 and 5 below, so no database lock is held during OCR.

**Happy path: the sign matches**

1. **Input:** the Student sends the photo with an `Idempotency-Key`.
2. **2.0 Run game sessions** locks the game and its current location in D5, and checks the location is in Stage 2 with attempts left.
3. **3.0 Verify sign photos** re-encodes the photo, takes a place in the OCR queue, then saves it to D8 and reserves an attempt in D6. *Commit.*
4. **3.0** reads the sign by OCR and compares it with the accepted answers that 2.0 copied into D5 when the location was drawn.
5. **2.0** records the result in D6, marks the location finished in D5, and asks **4.0 Manage classes & engagement** to add points, streak and badges in D7. It reads the feedback audio from D4 and stores the full response in D6 for replays. *Commit.*
6. **Output → Student:** `match`, 100 points, the feedback audio links, and the next clue, or the game summary after the last location **[O]** `game/photo.py`.

**Failure path: where it can go wrong, and where it is handled**

Every error below is an `AppError` raised inside a module, turned into the standard `{"error": {code, message, details}}` body by the handler in `errors.py`, and none of them uses an attempt **[O]** `api/v1/verification.py`.

- **Before the route runs:**
  - over 10 uploads a minute → 429 `RATE_LIMITED` (`api/rate_limit.py`)
  - file over 5 MB → 413 `FILE_TOO_LARGE`, refused before it is read into memory (`api/body_limit.py`)
  - no token or a disabled account → 401 / 403 `ACCOUNT_DISABLED` (`accounts/interface.py`)
  - an admin account → 403 `FORBIDDEN_ROLE` (`accounts/interface.py`)
- **Step 2, 2.0 checks the game (D5):**
  - another student's game → 404 `NOT_FOUND` (`game/control.py`)
  - the game is paused, ended or idle for 24 h → 409 `SESSION_NOT_ACTIVE` (`game/control.py`)
  - arrival is not confirmed yet → 409 `INVALID_STAGE` (`game/progress.py`)
  - all 6 attempts are used → 409 `ATTEMPTS_EXHAUSTED` (`game/photo.py`)
- **Step 3, 3.0 takes the photo (D6, D8):**
  - not a readable JPEG or PNG, or over 25 megapixels → 415 `UNSUPPORTED_MEDIA_TYPE` (`verification/images.py`)
  - the same key sent with a different photo → 422 `IDEMPOTENCY_KEY_REUSED` (`verification/attempts.py`)
  - another photo of this location is still being read → 409 `UPLOAD_IN_PROGRESS` with `Retry-After` (`verification/attempts.py`)
  - 2 photos are being read and 10 are waiting → 503 `OCR_BUSY` with `Retry-After: 5`; nothing is saved to D6 or D8 (`verification/ocr_queue.py`) **[O]** `tests/backend/test_ocr_queue.py`
- **Steps 4–5, OCR and counting:**
  - reading takes too long → 503 `OCR_BUSY` (`verification/ocr_queue.py`)
  - OCR or the counting step crashes → the route rolls back, calls `release_photo` to mark the attempt `error` in D6 so it is not counted, and the Student gets 500 `INTERNAL_ERROR` with no internal details and can resend with the same key (`api/v1/verification.py`)
  - the location was shuffled while the photo was read → 409 `STATE_CHANGED` (`game/progress.py`)

![Level 1 DFD](../docs/architecture/dfd_level1_overview.svg)

## B8. Backend API

The backend API serves two clients now: Swagger UI at `/docs`, and our GPS replay script `utils/gps_replay.py`, which plays a recorded walking route in a game **[O]** `README.md`. 
We decided to use a **versioned REST API under `/api/v1`** with JSON, Bearer JWT tokens and an **OpenAPI document generated by FastAPI** for all interactions with the backend, because every game action is one request and one answer. A GPS ping gets its closer or farther feedback, and a photo upload gets its match result, in the same response **[O]** #308, #492. Even the class leaderboard is a plain GET, so the server never has to push data **[O]** `api/v1/class_reports.py`. 
Benefits for using this approach include:
- **One contract generated from our code.** Each of the 76 operations has its own `operationId` and lists its error codes. On every push to `main`, CI exports `openapi.json` and the module dependency graph and publishes both on our docs site, https://cosc499-team12.netlify.app, so nobody keeps a copy in sync by hand **[O]** `.github/workflows/pages.yml`, #271, #375.
- **One error format**, `{"error": {code, message, details}}`, where a 500 never shows internals **[O]** #158.
- **Safe retries.** A photo sent again with the same `Idempotency-Key` returns the first result and uses no extra attempt **[O]** #488, #492.

**Possible risks** include request floods, OCR falling behind, and media URLs that are opened without a token.

To mitigate **request floods and password guessing** (many players call the API from one shared network IP, or someone tries many passwords on one email), we implemented **rate limits on every route**, each answering 429 `RATE_LIMITED` with `Retry-After` and listed in every operation's OpenAPI responses: 120 requests a minute per signed-in user (per IP only without a token), 10 photo uploads a minute per user, 100 logins and 100 sign-ups a minute per IP, and 5 logins a minute per email and IP **[O]** `api/rate_limit.py`, `tests/backend/test_rate_limit_keys.py`, #314, #390, #394. A player can send at most one GPS ping every 2 seconds, so pings alone stay at 30 a minute, well below their 120 **[O]** `config.py`. Where the counters are kept is in B5 (4).

To mitigate **OCR falling behind** (several players upload a photo of the same sign within seconds, or uploads keep coming while 10 already wait), we implemented **503 `OCR_BUSY` with `Retry-After: 5`**, returned before anything is saved, so the client resends the same request with the same `Idempotency-Key` and loses no attempt **[O]** `verification/ocr_queue.py`, #495. The queue reads at most 2 photos at once. In our latest load test the game stayed fast, but photo checks had to wait when many students uploaded at the same time **[I]**. So we plan to move OCR into its own worker and find faster ways to read, without changing this API **[A]**; how the queue is kept is in B5 (4).

To mitigate **media that cannot send a token** (a clue's audio URL from the game response is opened directly in a browser tab, which sends no token, or the link is shared after the game), we implemented **HMAC-SHA256 signed links that expire after 15 minutes**. The signature is the permission, and an old link returns 403 **[O]** `services/storage.py`, #162, #177.

<sub>**PRs cited:** [#158](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/158) feat: add shared error codes and handlers for the standard error format · [#162](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/162) feat: add StorageService for signed, expiring media URLs · [#177](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/177) feat: add StorageService.save and the signed media route · [#271](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/271) ci: generate openapi and dependency graph in CI instead of committing them · [#375](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/375) ci: deploy the docs site to Netlify instead of GitHub Pages · [#308](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/308) feat: add POST /games/{id}/navigation/ping (A19 part 4) · [#314](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/314) feat: Rate Limiting (A2) · [#390](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/390) feat: key the global rate limit on the signed-in user, 120 per minute · [#394](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/394) feat: limit registration to 100 per minute per IP · [#488](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/488) feat: record photo attempts and replay Idempotency-Keys (A10 p5a) · [#492](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/492) feat: two-phase photo route with Idempotency-Key replays (A10 p7d) · [#495](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/495) feat: add the OCR queue: 2 reads at once, OCR_BUSY when 10 wait (A10)</sub>

## B9. Traceability matrix

> 👤 **Owner:** Eddy · **Contributors:** everyone fills the rows for their own requirements; must match the video

The following traceability matrix shows the list of requirements completed in this milestone and their associated tests:

| Req ID | Requirement | Impl PR | Test file | Test PR |
|---|---|---|---|---|
| **[TODO]** | **[TODO]** | #**[TODO]** | `tests/backend/test_<…>.py` | #**[TODO]** |
| A1 | Register with an email, username and password, optionally joining a class with an access code | [#167](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/167), [#215](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/215) | `test_register.py` | [#167](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/167), [#215](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/215) |
| A2 | Sign in with rotating refresh tokens; change password, which signs out other devices; rate limits: 5 logins a minute per email and IP, 100 logins and 100 sign-ups a minute per IP, 120 requests a minute per user, 10 photos a minute per user | [#254](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/254), [#286](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/286), [#314](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/314), [#325](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/325), [#390](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/390), [#392](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/392), [#394](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/394), [#399](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/399), [#560](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/560), [#565](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/565) | `test_login.py`, `test_login_refresh_races.py`, `test_change_password.py`, `test_rate_limit.py`, `test_rate_limit_keys.py` | [#266](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/266), [#286](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/286), [#325](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/325), [#328](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/328), [#390](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/390), [#392](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/392), [#394](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/394), [#399](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/399), [#560](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/560), [#561](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/561), [#565](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/565) |
| A3 | Email verification and password reset; a reset revokes every refresh token | [#175](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/175), [#176](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/176), [#183](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/183), [#184](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/184), [#185](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/185), [#186](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/186), [#334](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/334), [#336](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/336) | `test_email_schema.py`, `test_email_service.py`, `test_email_sender.py`, `test_email_delivery.py`, `test_email_links.py`, `test_password_links.py`, `test_login.py` | [#175](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/175), [#176](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/176), [#183](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/183), [#184](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/184), [#185](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/185), [#186](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/186), [#334](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/334), [#336](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/336) |
| A4 | Role-based access: system roles and per-class roles on every route, class staff checked once in `require_class_role`; students never get a field that gives a location away | [#180](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/180), [#181](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/181), [#379](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/379), [#388](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/388) | `test_role_access.py`, `test_authorization_table.py`, `test_student_responses.py`, `test_answer_leaks.py`, `test_game_ownership.py` | [#180](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/180), [#379](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/379), [#380](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/380), [#383](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/383), [#388](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/388), [#559](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/559) |
| A5 | Join class follow-up: `PATCH /me/profile` calls one accounts service | [#538](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/538) | `test_current_class.py` | [#538](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/538) |
| A7 | Start a class or Practice game; end open games when a class is archived or a student leaves | [#154](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/154), [#161](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/161), [#170](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/170), [#188](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/188), [#194](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/194), [#196](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/196) | `test_game_schema.py`, `test_start_game.py`, `test_game_sessions.py`, `test_game_interface.py`, `test_start_game_api.py` | [#154](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/154), [#161](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/161), [#170](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/170), [#188](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/188), [#194](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/194), [#196](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/196) |
| A8 | Pause and resume a game; end idle games | [#255](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/255), [#257](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/257), [#258](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/258), [#259](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/259), [#401](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/401), [#480](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/480) | `test_game_control.py`, `test_game_control_api.py`, `test_expire_sessions.py` | [#255](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/255), [#257](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/257), [#258](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/258), [#259](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/259), [#401](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/401), [#480](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/480) |
| A9 | Quit, reset (3 a day) and shuffle (2 a game) | [#277](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/277), [#279](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/279), [#280](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/280), [#281](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/281), [#283](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/283), [#284](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/284) | `test_quit_game.py`, `test_reset_game.py`, `test_game_control_api.py`, `test_shuffle_game.py`, `test_shuffle_game_api.py` | [#277](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/277), [#279](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/279), [#280](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/280), [#281](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/281), [#283](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/283), [#284](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/284) |
| A11 | Draw 5 random locations, with carry-over after a quit; a Basic game draws from one building | [#187](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/187), [#196](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/196), [#475](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/475) | `test_draw_locations.py`, `test_draw_buildings.py`, `test_start_game_api.py` | [#187](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/187), [#196](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/196), [#475](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/475) |
| A15 | Game language: the current class sets it, Practice picks one | [#235](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/235), [#240](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/240), [#241](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/241), [#244](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/244), [#247](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/247) | `test_current_class.py`, `test_profile_api.py`, `test_game_interface.py` | [#235](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/235), [#240](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/240), [#241](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/241), [#244](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/244), [#247](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/247) |
| A16 | Record each play of the current location's clue, for class analytics | [#442](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/442), [#570](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/570) | `test_clue_plays.py` | [#442](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/442), [#570](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/570) |
| A17 | Archive class follow-up: end class games through the game interface | [#470](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/470) | `test_game_interface.py`, `test_leave_class.py` | [#470](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/470) |
| A18 | Each eligible location's building, from the content interface | [#474](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/474) | `test_content_eligibility.py` | [#474](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/474) |
| A19 | Stage 1 GPS guidance (closer/farther, weak GPS) and confirm arrival; GPS replay of walked routes | [#305](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/305), [#306](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/306), [#307](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/307), [#308](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/308), [#309](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/309), [#318](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/318), [#319](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/319), [#320](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/320), [#326](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/326), [#340](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/340) | `test_navigation_logic.py`, `test_current_location.py`, `test_navigation_ping.py`, `test_confirm_arrival.py`, `test_navigation_races.py`, `test_gps_replay_api.py`, `tests/utils/test_gps_replay*.py` | [#305](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/305), [#306](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/306), [#307](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/307), [#308](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/308), [#309](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/309), [#310](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/310), [#318](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/318), [#319](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/319), [#320](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/320), [#326](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/326), [#327](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/327), [#340](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/340), [#577](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/577), [#578](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/578) |
| A21 | An admin exports a user's data as JSON, or deletes (anonymises) the account after re-typing the username | [#458](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/458), [#459](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/459), [#460](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/460), [#461](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/461) | `test_admin_user_export_api.py`, `test_admin_user_delete_api.py`, `test_privacy_requests.py` | [#458](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/458), [#460](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/460), [#461](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/461) |
| A22 | Log out: revoke this device's refresh-token family | [#323](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/323) | `test_logout.py` | [#323](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/323) |
| A23 | Game history and game summary (points, level, badges, streak) | [#349](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/349), [#350](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/350), [#351](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/351), [#352](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/352), [#471](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/471), [#477](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/477), [#581](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/581) | `test_game_history.py`, `test_game_engagement.py`, `test_game_summary_api.py` | [#349](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/349), [#350](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/350), [#351](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/351), [#352](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/352), [#471](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/471), [#477](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/477), [#581](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/581) |
| A24 | View account information (`GET /me/profile`) | [#324](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/324), [#415](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/415) | `test_account_info.py`, `test_profile_api.py` | [#324](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/324), [#415](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/415) |
| A25 | Game status: the current game and one game | [#248](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/248), [#249](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/249), [#250](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/250), [#480](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/480) | `test_game_status.py`, `test_game_status_api.py` | [#248](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/248), [#249](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/249), [#250](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/250), [#480](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/480) |
| A26 | A class owner invites or removes TAs; the invitee lists, accepts or declines invitations | [#481](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/481), [#482](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/482), [#484](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/484), [#485](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/485) | `test_class_staff_service.py`, `test_class_staff_api.py` | [#481](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/481), [#484](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/484) |
| A27 | Admin API: staff accounts (create, list, deactivate, reactivate, content rights), set-password and `create-admin`, account lookup and email correction, reset links, class transfer, audit log | [#410](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/410), [#439](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/439), [#440](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/440), [#445](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/445), [#504](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/504), [#505](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/505), [#506](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/506), [#507](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/507) | `test_audit_service.py`, `test_admin_staff_api.py`, `test_admin_user_status_api.py`, `test_create_admin.py`, `test_admin_user_update_api.py`, `test_admin_class_transfer_api.py`, `test_admin_user_lookup_api.py`, `test_admin_reset_link_api.py` | [#410](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/410), [#439](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/439), [#440](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/440), [#445](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/445), [#504](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/504), [#505](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/505), [#506](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/506), [#507](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/507) |

<sub>**PRs cited:** [#167](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/167) feat: (A1) Sign-Up basic implementation · [#215](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/215) feat: Add enrollment to user register (A1) · [#254](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/254) feat: Sign-in (A2 part 1) · [#266](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/266) test: Login tests (A2 part 2) · [#286](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/286) fix: Sign-In Followup (A2) · [#314](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/314) feat: Rate Limiting (A2) · [#390](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/390) feat: key the global rate limit on the signed-in user, 120 per minute · [#180](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/180) feat: (A4) Role-based access dependencies (part 1) · [#181](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/181) feat: (A4) Role-based access (part 2) · [#559](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/559) test: check routes against the Authorization table, game ownership and answer leaks (#18) · [#458](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/458) feat: User JSON export (A21 p1) · [#459](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/459) feat: Export user game, points, photos (A21 p2) · [#460](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/460) feat: Account anonymization (A21 p3) · [#461](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/461) feat: Anonymization follow-up (A21 p4) · [#323](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/323) feat: User Logout (A22) · [#324](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/324) feat: GET /me/profile route (A24) · [#415](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/415) fix: GET me/profile returns class names and languages · [#481](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/481) feat: Invite TA module (A26 p1) · [#482](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/482) feat: remove teaching assistants and accept invitations (A26 p2) · [#484](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/484) feat: List, accept and decline TA invitations (A26 p3) · [#485](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/485) feat: Invite and remove TAs through the class routes (A26 p4) · [#410](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/410) feat: Audit Log Service (A27 p1) · [#439](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/439) feat: admin router and POST /admin/staff (A27 p2) · [#440](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/440) feat: GET /admin/staff (A27 p3) · [#445](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/445) feat: Admins deactivate and reactivate staff accounts (A27 p4) · [#504](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/504) feat: POST /auth/set-password and create-admin command (A27 p5) · [#505](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/505) feat: PATCH /admin/users/{id} for content rights and email correction (A27 p6) · [#506](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/506) feat: POST /admin/classes/{id}/transfer (A27 p7) · [#507](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/507) feat: GET /admin/users and POST /admin/users/{id}/reset-link (A27 p8) · [#325](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/325) feat: Add changePassword route · [#560](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/560) fix: move change-password logic into the accounts service (#456) · [#561](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/561) refactor: Split the refresh-race tests out of test_login.py</sub>

## B10. Test coverage

By using **pytest-cov** (`pytest --cov=app --cov-report=term-missing`, CI step "Run tests with coverage") to check for test coverage, we found that our tests have **99.57%** line coverage (6,793 statements, 29 missed; 2,575 tests passed, 8 skipped) because the CI `backend` job on `main` reports it **[O]** [CI run](https://github.com/COSC-499-W2026/capstone-project-team-12/actions/runs/49075759261/job/150959284047), commit `723781f`. CI fails any PR whose coverage drops below **95%** (`--cov-fail-under=95`), and writes the uncovered lines into the job summary **[O]** `.github/workflows/ci.yml`.

![Coverage summary from the CI backend job on main](team/img/coverage-m1.png)

---

## Appendix (optional): Level 2 DFDs

Not required by the rubric. `docs/architecture/dfd_level2_manage_accounts.svg` · `dfd_level2_run_game_sessions.svg` · `dfd_level2_verify_sign_photos.svg` · `dfd_level2_manage_classes_engagement.svg` · `dfd_level2_manage_content.svg`
