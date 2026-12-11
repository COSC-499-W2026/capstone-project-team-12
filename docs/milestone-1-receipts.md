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
| D1 Users & Auth | `users`, `refresh_tokens`, `email_tokens`, `admin_audit_log` **[TODO: confirm store for the last two]** | 1.0 accounts |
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
| D1 | **[TODO]** | **[TODO]** | **[TODO]** | **[TODO]** |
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

This data **[TODO: name]** may be vulnerable to **[TODO: privacy issue]**. Therefore, it uses a privacy-based sanitization by **[TODO: method]**. We considered alternative privacy solutions such as **[TODO: why not]**.

Candidates: deleted accounts (`accounts/anonymise.py`), photos after 90 days and stored responses after 24 h (`verification/purge.py`, `purge-media` job), personal export (`accounts/export.py`).

## D5. Encryption

> 👤 **Owner:** Kaedyn

This data **[TODO: names]** stores sensitive information and uses the encryption method **[TODO: name and approach]**. We considered alternative encryption methods such as **[TODO: why not]**.

| Data | Protection on `main` | File |
|---|---|---|
| Passwords | bcrypt salted hash (one-way, **not** encryption) | `accounts/password.py` |
| Refresh tokens | SHA-256 hash stored, raw token never saved | `accounts/tokens.py` |
| Access tokens | JWT signed with HS256 (tamper-proof, **not** encrypted) | `accounts/tokens.py` |
| Media links | HMAC-SHA256 signature + expiry | `services/storage.py` |
| Email in transit | STARTTLS required outside dev when SMTP login is set | `config.py` |

**Limitation:** no reversible or at-rest encryption on `main`; HTTPS depends on deployment. **[TODO: confirm]**

## D6. Access control

> 👤 **Owner:** Kaedyn

The data **[TODO: name]** has access controls that restrict **[TODO: read or write]** privileges to the user group **[TODO: group]**. We considered alternative privileges such as **[TODO: why not]**.

Roles: `UserRole`, `ClassStaffRole` in `models/enums.py`. Evidence: `tests/backend/test_authorization_table.py` (every route vs the spec's Authorization table), `tests/backend/test_role_access.py`.

**Limitation (Data section):** **[TODO]**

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
| 1.0 Accounts (`app/accounts`) | **[TODO]** | **[TODO]** | **[TODO]** |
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

The system adopts a **[TODO: stateful or stateless]** approach to state management because **[TODO]**. This method is done by **[TODO: steps]**. Benefits for using this approach include **[TODO]**. Possible risks include **[TODO]**.

To mitigate **[TODO: risk]**, we implemented **[TODO: solution]**.
We considered alternative solutions such as **[TODO: why not]**.
*(Repeat for additional risks mitigated.)*

| State | Kept where | File |
|---|---|---|
| Who is logged in | JWT access token (client) + refresh tokens in D1 | `accounts/tokens.py`, `accounts/logout.py` |
| Game progress | D5 `game_sessions`, `session_locations` | `game/sessions.py`, `game/control.py` |
| Rate limit counters | **[TODO]** | `services/limiter.py` |

**Limitation:** **[TODO]**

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

Every feature shown in the video must have a row.

## B10. Test coverage

> 👤 **Owner:** Mia

By using **pytest-cov** (`pytest --cov=app --cov-report=term-missing`, CI step "Run tests with coverage") to check for test coverage, we found that our tests have **[TODO]**% coverage because **[TODO: CI run link + commit SHA]**.

**[TODO: one screenshot of the coverage summary]**

**Limitation:** **[TODO: e.g. line coverage, not branch; excluded modules]**

---

## Appendix (optional): Level 2 DFDs

Not required by the rubric. `docs/architecture/dfd_level2_manage_accounts.svg` · `dfd_level2_run_game_sessions.svg` · `dfd_level2_verify_sign_photos.svg` · `dfd_level2_manage_classes_engagement.svg` · `dfd_level2_manage_content.svg`
