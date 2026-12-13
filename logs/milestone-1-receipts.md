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
| B2 Architecture diagram | Mia | everyone (own component) |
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
- Every section ends with one **Limitation:** line. Cite file paths, not screenshots. The only screenshot is coverage (B10).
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

## D1. Data model (one line per category above)

> 👤 **Owner:** Fabiha · **Contributors:** everyone fills the row for their own store

This data **[TODO: category, e.g. D5 Game Sessions]** is modeled as **[TODO: data type]** because **[TODO: reason]**. We considered alternative models such as **[TODO: why not]**.

| Store | Modeled as | Reason | Alternative rejected | Tag + evidence |
|---|---|---|---|---|
| D1 | Relational tables in PostgreSQL: one `users` row per account (`role` checked against `UserRole`, `can_manage_content` flag), with child tables `refresh_tokens` (hash, `family_id`, `replaced_by`), `email_tokens` (hash, purpose, expiry) and `admin_audit_log` (JSONB `details`) | Every token, emailed link and audit entry belongs to one account, so foreign keys and unique indexes (lowercase `email`, `lower(username)`, `token_hash`) let PostgreSQL itself refuse duplicates and orphans, and one sign-in is revoked by updating its token family | One table per role (students, teachers, admins), rejected because tokens and audit entries would each need a foreign key to three tables and a TA can be a student or a teacher; and refresh tokens kept only on the client, rejected because they must be revocable | **[O]** `models/accounts.py` (alternatives **[I]**) |
| … one row per store D1–D8 | | | | |

## D2. Input validation

> 👤 **Owner:** Eddy

This data **[TODO: name]** uses the input validation to ensure it adheres to **[TODO: indicate pattern]**.

| Data | Pattern enforced | Where (file) | Test |
|---|---|---|---|
| **[TODO: e.g. sign photo upload]** | **[TODO]** | `services/uploads.py` / `api/body_limit.py` | **[TODO]** |
| **[TODO: e.g. register / login body]** | **[TODO]** | `api/v1/schemas.py` | **[TODO]** |
| **[TODO: e.g. bulk location / audio import]** | **[TODO]** | `content/schemas.py`, `content/location_import.py` | **[TODO]** |

## D3. Security-based sanitization

> 👤 **Owner:** Eddy

This data **[TODO: name]** may be vulnerable to **[TODO: security issue]**. Therefore, it uses a security-based sanitization by **[TODO: method]**. We considered alternative security solutions such as **[TODO: why not]**.

Candidates: sign photos (`verification/images.py` re-encodes uploads), media URLs (`services/storage.py` HMAC-signed links), login/sign-up (`api/rate_limit.py`).

## D4. Privacy-based sanitization

> 👤 **Owner:** Kaedyn

This data **a student's personal data once an admin deletes their account: email and username (D1), the last GPS position at each location (D5), and sign photos with their OCR text (D6, D8)** may be vulnerable to **re-identification, because the student's games, points and enrolments are kept for class statistics and stay visible to teachers** **[I]** from `tests/backend/test_admin_user_delete_api.py`. Therefore, it uses a privacy-based sanitization by **anonymising the account in one transaction: the email becomes `deleted-<id>@deleted.invalid` and the username `deleted-user-…`, the password hash is cleared, refresh tokens are revoked, email tokens and outbox rows are deleted, GPS positions are cleared and photos are deleted** **[O]** `accounts/anonymise.py`; **the daily `purge-media` job also deletes every photo after 90 days and clears stored responses 24 h after their location finished** **[O]** #563. We considered alternative privacy solutions such as **hard-deleting the user row, rejected because it would remove the student's results and change class totals, leaderboards and past exports** **[I]** from #460, **and only deactivating the account, rejected because the email, username, positions and photos would still identify the student** **[I]** from `accounts/staff.py`.

Candidates: deleted accounts (`accounts/anonymise.py`), photos after 90 days and stored responses after 24 h (`verification/purge.py`, `purge-media` job), personal export (`accounts/export.py`).

<sub>**PRs cited:** [#460](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/460) feat: Account anonymization (A21 p3) · [#563](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/563) feat: purge-media deletes old sign photos and clears old responses (#94)</sub>

**Limitation:** on `main`, audio problem reports are not anonymised: deleting an account leaves the student's `audio_reports` rows unchanged, including the optional free-text `note` (up to 200 characters in the student's own words) **[O]** `accounts/anonymise.py`, which content managers can still read, so anything identifying in a note outlives the deletion **[O]** `api/v1/audio_reports.py`.

## D5. Encryption

> 👤 **Owner:** Kaedyn

This data **passwords (`users.password_hash`) and refresh tokens (`refresh_tokens.token_hash`) in D1** stores sensitive information and uses the encryption method **one-way hashing, not reversible encryption: bcrypt with a random salt and cost 12 for passwords** **[O]** `accounts/password.py` **and SHA-256 of a 32-byte random token for refresh tokens, so the raw token is never saved** **[O]** #254. We considered alternative encryption methods such as **reversible encryption (e.g. AES with a server key), rejected because the server only compares secrets and never needs them back, so one leaked key would expose every password** **[I]** from `accounts/password.py`, **and plain SHA-256 for passwords, rejected because it is fast to brute-force, unlike bcrypt's cost factor (a fast hash is safe for refresh tokens only because they are 256 random bits)** **[I]** from `accounts/tokens.py`.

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

Roles: `UserRole`, `ClassStaffRole` in `models/enums.py`. Evidence: `tests/backend/test_authorization_table.py` (every route vs the spec's Authorization table), `tests/backend/test_role_access.py`.

<sub>**PRs cited:** [#180](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/180) feat: (A4) Role-based access dependencies (part 1)</sub>

**Limitation (Data section):** the admin export still returns an empty `photos` list although sign photos are now stored until purged, so an export misses data the spec says it includes **[O]** `accounts/export.py`.

---

# Backend

## B1. Architectural pattern

> 👤 **Owner:** Mia

The system uses **[TODO: architectural pattern]** because **[TODO: requirements/constraints]**. Benefits for using this pattern include **[TODO]**. Possible risks include **[TODO]**.

To mitigate **[TODO: risk]**, we implemented **[TODO: solution]**.
We considered alternative solutions such as **[TODO: why not]**.
*(Repeat for additional risks mitigated.)*

Facts to build on [O]: 5 component packages (`accounts`, `game`, `verification`, `engagement`, `content`) + shared core (`config`, `db`, `errors`, `models`, `services`); components call each other only via `interface.py`; no import cycles; only the entry layer commits. Enforced by `utils/dep_graph.py --check` in CI.

**Limitation:** **[TODO]**

## B2. System architecture diagram

> 👤 **Owner:** Mia · **Contributors:** everyone fills the row for their own component

The system architecture diagram consists of the following major components: **[TODO: list below]**. This structure has low coupling because **[TODO]**. This structure has high cohesion because **[TODO]**. This design is scalable because **[TODO: use a future requirement, e.g. M2 React app, more buildings, more classes]**.

| Component | Responsibility (1 line) | Low coupling because | High cohesion because |
|---|---|---|---|
| Routers `/api/v1` | **[TODO]** | **[TODO]** | **[TODO]** |
| 1.0 Accounts (`app/accounts`) | Identity and permissions: sign-up, sign-in and tokens, email links, profile, role checks, TA invitations, and the admin API (staff accounts, reset links, class transfer, export, anonymise, audit log) **[O]** `accounts/interface.py` | The routers and other components reach it only through `accounts/interface.py` (e.g. `get_current_user`, `require_class_role`), and it changes other components' data only through their interfaces: anonymising calls `game.clear_positions` and `verification.delete_user_photos` instead of writing their tables **[O]** `accounts/anonymise.py` | Every module works on who a user is and what they may do (D1 accounts and tokens, and the TA rows of D3), one use case per file (`register.py`, `login.py`, `logout.py`, `staff.py`, `export.py`, `anonymise.py`) **[I]** from `src/backend/app/accounts/` |
| 2.0 Game (`app/game`) | **[TODO]** | **[TODO]** | **[TODO]** |
| 3.0 Verification (`app/verification`) | **[TODO]** | **[TODO]** | **[TODO]** |
| 4.0 Engagement (`app/engagement`) | **[TODO]** | **[TODO]** | **[TODO]** |
| 5.0 Content (`app/content`) | **[TODO]** | **[TODO]** | **[TODO]** |
| Shared core (`models`, `services`, …) | **[TODO]** | **[TODO]** | **[TODO]** |
| PostgreSQL 16 (D1–D7), media volume (D8) | **[TODO]** | | |
| Scheduler container, SMTP provider | **[TODO]** | | |

![System architecture](docs/architecture/system_architecture.svg)

**Limitation:** **[TODO]**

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

Facts [O]: PostgreSQL 16 for D1–D7, files on a media volume for D8 (`docker-compose.yml`); Alembic migrations run on api start; row locks in `services/locks.py`. Data categories: see D0.

**Limitation:** **[TODO]**

## B4. Synchronous / asynchronous data processing

> 👤 **Owner:** Eddy

The system uses **[TODO: synchronous or asynchronous]** data processing because **[TODO]**. This method is done by **[TODO: steps]**. Benefits for using this approach include **[TODO]**. Possible risks include **[TODO]**.

To mitigate **[TODO: risk]**, we implemented **[TODO: solution]**.
We considered alternative solutions such as **[TODO: why not]**.
*(Repeat for additional risks mitigated.)*

| Work | Sync / async | How (fact [O]) | File |
|---|---|---|---|
| API requests | **[TODO]** | FastAPI routes | `api/v1/` |
| Photo OCR | **[TODO]** | queue: max 2 reads at once, 503 `OCR_BUSY` when 10 wait | `verification/ocr_queue.py` |
| Emails | **[TODO]** | outbox table, `send-emails` job every minute | `services/email.py`, `src/backend/crontab` |
| Idle sessions | **[TODO]** | `expire-sessions` every 5 min | `src/backend/crontab` |
| Old photos | **[TODO]** | `purge-media` daily | `verification/purge.py` |

**Limitation:** **[TODO]**

## B5. State management

> 👤 **Owner:** Kaedyn · **Contributors:** Mia fills the game-state row

The system adopts a **stateless** approach to state management because **a student's game must survive a closed tab, a dropped campus Wi-Fi connection or an API restart and be resumable later, so no request may rely on memory left by an earlier one** **[I]** from `game/control.py`. This method is done by **(1) login issues a signed 60-minute JWT access token and a 14-day refresh token stored hashed in D1; (2) every request sends the access token and `get_current_user` reloads the user from D1; (3) the route reads and changes the game rows in D5 in one transaction, which the entry layer commits** **[O]** `accounts/interface.py`. Benefits for using this approach include **no committed progress is lost on a crash or redeploy, a deactivated or deleted account is refused on its very next request, and each request can be tested on its own** **[I]** from `tests/backend/test_role_access.py`. Possible risks include **(a) an issued access token can't be revoked: a student logs out on a shared lab computer (normal use) or an admin deletes an account mid-game (edge case)** **[O]** `accounts/logout.py`; **(b) rate-limit counters and the OCR queue are kept in process memory: every redeploy resets them (normal use), and a second API worker would get its own counters, doubling every limit (edge case)** **[I]** from `services/limiter.py`; **(c) two requests change the same rows at once: a student double-taps Start (normal use), or a login runs while an admin deletes the account (edge case)** **[O]** `services/locks.py`.

To mitigate **(a) unrevocable access tokens**, we implemented **a reread of the user row on every request, which refuses a deactivated or deleted account with 403 `ACCOUNT_DISABLED`** **[O]** `tests/backend/test_role_access.py`, **and refresh-token families kept server-side that logout revokes, so that device can't get a new access token** **[O]** #323.
We considered alternative solutions such as **server-side sessions or a token denylist checked on every request, rejected because the per-request reread already blocks disabled accounts and a session store would bring back the per-server state this design avoids** **[I]** from `accounts/logout.py`.

To mitigate **(b) state kept in process memory**, we implemented **one Uvicorn worker, pinned in both the image and `docker-compose.yml`, so there is exactly one set of counters and one OCR queue; a restart only gives clients a fresh one-minute window, never access they didn't have** **[O]** `src/backend/Dockerfile`.
We considered alternative solutions such as **shared counters in Redis, rejected for M1 because it adds a service to run on one server for an API that has only one process** **[I]** from `services/limiter.py`.

To mitigate **(c) concurrent changes to the same rows**, we implemented **PostgreSQL row locks taken before any check (`lock_user` / `lock_active_user`, `SELECT … FOR NO KEY UPDATE`), so the second request waits and then sees what the first one committed** **[O]** `tests/backend/test_user_lock.py`.
We considered alternative solutions such as **a lock in Python memory, rejected because it would be more per-process state and wouldn't cover the scheduler container, which writes the same game rows** **[I]** from `src/backend/crontab`.
*(Repeat for additional risks mitigated.)*

| State | Kept where | File |
|---|---|---|
| Who is logged in | JWT access token (client) + refresh tokens in D1 | `accounts/tokens.py`, `accounts/logout.py` |
| Game progress | D5 `game_sessions`, `session_locations` | `game/sessions.py`, `game/control.py` |
| Rate limit counters | API process memory (`limits` `MemoryStorage`, fixed one-minute windows), reset on restart | `services/limiter.py` |

<sub>**PRs cited:** [#323](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/323) feat: User Logout (A22)</sub>

**Limitation:** an access token still works for up to 60 min after logout **[O]** `accounts/logout.py`, and the in-memory counters and OCR queue tie the API to one process, so replicas can't be added until they move to shared storage **[O]** `verification/ocr_queue.py`.

## B6. Level 0 DFD

> 👤 **Owner:** Fabiha

The Level 0 DFD consists of the following major components: process 0 Run Hunt Game System; external entities Student, Teacher / TA, Admin, Content Manager, Email Provider.

**[TODO: interaction of each entity with the system, 1 line each.]**

![Level 0 DFD](docs/architecture/dfd_level0_context.svg)

**Limitation:** **[TODO]**

## B7. Level 1 DFD

> 👤 **Owner:** Mia

The Level 1 DFD consists of the following major processes: 1.0 Manage accounts, 2.0 Run game sessions, 3.0 Verify sign photos, 4.0 Manage classes & engagement, 5.0 Manage content, plus scheduler jobs 1.5, 2.8, 3.6. **[TODO: responsibility, 1 line each]**

| Path | Input | Processes triggered | Data stores | Output → entity | Error raised / handled where |
|---|---|---|---|---|---|
| Happy: **[TODO: flow]** | **[TODO]** | **[TODO]** | **[TODO]** | **[TODO]** | — |
| Failure: **[TODO: same flow]** | **[TODO]** | **[TODO]** | **[TODO]** | **[TODO]** | **[TODO: file, error code from `errors.py`]** |

![Level 1 DFD](docs/architecture/dfd_level1_overview.svg)

**Limitation:** **[TODO]**

## B8. Backend API

> 👤 **Owner:** Mia

The backend API must serve **[TODO: clients + deployment constraints]**. We decided to use **[TODO: API architecture]** for all interactions with the backend because **[TODO]**. Benefits for using this approach include **[TODO]**. Possible risks include **[TODO]**.

To mitigate **[TODO: risk]**, we implemented **[TODO: solution]**.
*(Repeat for additional risks mitigated.)*

Facts [O]: clients now are Swagger UI, `utils/gps_replay.py`, Postman (planned); M2 adds the React app behind nginx. Routes under `/api/v1` with JWT; conventions in `docs/api-conventions.md`. Mitigation files: `api/rate_limit.py`, `api/body_limit.py`, `test_authorization_table.py`, README "Behind a reverse proxy".

**Limitation:** **[TODO]**

## B9. Traceability matrix

> 👤 **Owner:** Eddy · **Contributors:** everyone fills the rows for their own requirements; must match the video

The following traceability matrix shows the list of requirements completed in this milestone and their associated tests:

| Req ID | Requirement | Impl PR | Test file | Test PR | In video? |
|---|---|---|---|---|---|
| **[TODO]** | **[TODO]** | #**[TODO]** | `tests/backend/test_<…>.py` | #**[TODO]** | Y/N |
| A1 | Register with an email, username and password, optionally joining a class with an access code **[O]** | #167, #215 | `tests/backend/test_register.py` | #167, #215 | N |
| A2 | Sign in with email and password and stay signed in with rotating refresh tokens; login and API rate limits **[O]** | #254, #286, #314 | `tests/backend/test_login.py`, `tests/backend/test_rate_limit.py` | #266, #390 | N |
| A4 | Role-based access: system roles and per-class roles on every route **[O]** | #180, #181 | `tests/backend/test_role_access.py`, `tests/backend/test_authorization_table.py` | #180, #559 | N |
| A21 | An admin exports a user's data as JSON, or deletes (anonymises) the account after re-typing the username **[O]** | #458, #459, #460, #461 | `tests/backend/test_admin_user_export_api.py`, `tests/backend/test_admin_user_delete_api.py`, `tests/backend/test_privacy_requests.py` | #458, #460, #461 | Y |
| A22 | Log out: revoke this device's refresh-token family **[O]** | #323 | `tests/backend/test_logout.py` | #323 | N |
| A24 | View account information (`GET /me/profile`) **[O]** | #324, #415 | `tests/backend/test_account_info.py`, `tests/backend/test_profile_api.py` | #324, #415 | N |
| A26 | A class owner invites or removes TAs; the invitee lists, accepts or declines invitations **[O]** | #481, #482, #484, #485 | `tests/backend/test_class_staff_service.py`, `tests/backend/test_class_staff_api.py` | #481, #484 | N |
| A27 | Admin API: staff accounts (create, list, deactivate, reactivate, content rights), set-password and `create-admin`, account lookup and email correction, reset links, class transfer, audit log **[O]** | #410, #439, #440, #445, #504, #505, #506, #507 | `tests/backend/test_audit_service.py`, `tests/backend/test_admin_staff_api.py`, `tests/backend/test_admin_user_status_api.py`, `tests/backend/test_create_admin.py`, `tests/backend/test_admin_user_update_api.py`, `tests/backend/test_admin_class_transfer_api.py`, `tests/backend/test_admin_user_lookup_api.py`, `tests/backend/test_admin_reset_link_api.py` | #410, #439, #440, #445, #504, #505, #506, #507 | Y |
| B24 | Change password: the current and a new password; other devices are signed out **[O]** | #325, #560 | `tests/backend/test_change_password.py` | #325 | N |

Every feature shown in the video must have a row.

<sub>**PRs cited (Kaedyn's rows):** [#167](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/167) feat: (A1) Sign-Up basic implementation · [#215](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/215) feat: Add enrollment to user register (A1) · [#254](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/254) feat: Sign-in (A2 part 1) · [#266](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/266) test: Login tests (A2 part 2) · [#286](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/286) fix: Sign-In Followup (A2) · [#314](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/314) feat: Rate Limiting (A2) · [#390](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/390) feat: key the global rate limit on the signed-in user, 120 per minute · [#180](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/180) feat: (A4) Role-based access dependencies (part 1) · [#181](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/181) feat: (A4) Role-based access (part 2) · [#559](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/559) test: check routes against the Authorization table, game ownership and answer leaks (#18) · [#458](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/458) feat: User JSON export (A21 p1) · [#459](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/459) feat: Export user game, points, photos (A21 p2) · [#460](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/460) feat: Account anonymization (A21 p3) · [#461](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/461) feat: Anonymization follow-up (A21 p4) · [#323](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/323) feat: User Logout (A22) · [#324](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/324) feat: GET /me/profile route (A24) · [#415](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/415) fix: GET me/profile returns class names and languages · [#481](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/481) feat: Invite TA module (A26 p1) · [#482](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/482) feat: remove teaching assistants and accept invitations (A26 p2) · [#484](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/484) feat: List, accept and decline TA invitations (A26 p3) · [#485](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/485) feat: Invite and remove TAs through the class routes (A26 p4) · [#410](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/410) feat: Audit Log Service (A27 p1) · [#439](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/439) feat: admin router and POST /admin/staff (A27 p2) · [#440](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/440) feat: GET /admin/staff (A27 p3) · [#445](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/445) feat: Admins deactivate and reactivate staff accounts (A27 p4) · [#504](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/504) feat: POST /auth/set-password and create-admin command (A27 p5) · [#505](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/505) feat: PATCH /admin/users/{id} for content rights and email correction (A27 p6) · [#506](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/506) feat: POST /admin/classes/{id}/transfer (A27 p7) · [#507](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/507) feat: GET /admin/users and POST /admin/users/{id}/reset-link (A27 p8) · [#325](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/325) feat: Add changePassword route · [#560](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/560) fix: move change-password logic into the accounts service (#456)</sub>

## B10. Test coverage

> 👤 **Owner:** Mia

By using **pytest-cov** (`pytest --cov=app --cov-report=term-missing`, CI step "Run tests with coverage") to check for test coverage, we found that our tests have **[TODO]**% coverage because **[TODO: CI run link + commit SHA]**.

**[TODO: one screenshot of the coverage summary]**

**Limitation:** **[TODO: e.g. line coverage, not branch; excluded modules]**

---

## Appendix (optional): Level 2 DFDs

Not required by the rubric. `docs/architecture/dfd_level2_manage_accounts.svg` · `dfd_level2_run_game_sessions.svg` · `dfd_level2_verify_sign_photos.svg` · `dfd_level2_manage_classes_engagement.svg` · `dfd_level2_manage_content.svg`
