# Week 12 Individual Logs
## Eddy Tian

(Nov. 23rd - Nov. 29th)

Tasks Completed:
This week I merged the request-body limit that had been open since week 9, and built the rest of the photo pipeline that requirement A10 needs for Idempotency-Key replays and the two-transaction upload. Before this week, the photo route on `main` ran OCR inside one transaction and kept no record of each attempt. Seven PRs:
- **Request-body limit**, in #296: a body over its route's limit is refused with 413 before it is read.
- **`photo_attempts` table** (D6), in #487.
- **Replays and reserving attempts**, in #488 (`find_replay`, `reserve_attempt`).
- **Recording OCR results**, in #490 (`read_sign`, `record_result`, `save_response`, `discard`).
- **The game's first phase**, in #491 (`begin_photo`, `release_photo`).
- **The game's second phase**, in #510 (`finish_photo`).
- **The two-phase photo route with Idempotency-Key**, in #492.

All seven were merged into `main` on Nov 29: #296 as `ee9d784`, #491 as `60e59cd`, #510 as `c545455` and #492 as `a37d371`. #487, #488 and #490 were stacked, so their commits reached `main` together in #490's merge (`9987513`). #492 was rebuilt on #510 after review. The PRs are in stack order: each one builds on the PR before it.

## For PR [#296](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/296): request-body limit

As part of requirements A10 (Test Case 3: "a file over 5 MB or not JPEG/PNG is rejected and uses no attempt") and A20 (Test Case 2: "Audio over 5 MB or 60 seconds ... is rejected"), a student uploads a sign photo and a content manager uploads a recording or a zip. Either upload must be refused if it is too large. The services already checked each file, but FastAPI reads the whole request body before any dependency runs, the token check included. A request of any size, even one without a token, was therefore read in full before it could be refused.

Therefore, I implemented `RequestBodyLimit`, an ASGI middleware in the new `app/api/body_limit.py`, so that an oversized body is refused before it is read. A route that takes a file declares its largest file with `@file_limit(...)`, and a multipart body to that route may be that size plus a 64 KB margin (413 `FILE_TOO_LARGE`). Every other body may be up to `MAX_REQUEST_BODY_MB` (1) and gets 413 `REQUEST_TOO_LARGE`, a new error code. A body is refused at once when its Content-Length is over the limit, and as soon as the limit is passed when it is sent chunked. The 413 response closes the connection. `document_body_limit` lists 413 in the OpenAPI document for every route that reads a body.

When the code was reviewed, it was noticed that the first version allowed every multipart body to a file route up to one shared limit (`MAX_UPLOAD_BODY_MB`, 500 MB), although the photo and audio routes take 5 MB at most. It also answered a JSON body that was too large with `FILE_TOO_LARGE`. Therefore, I gave each upload route its own limit through `@file_limit`: the media limit for photos and recordings, `MAX_IMPORT_FILE_KB` for the CSV import and the new `MAX_IMPORT_ZIP_MB` (500) for the zip imports. I also added `REQUEST_TOO_LARGE` for bodies that are not files. 

The PR does not contain a temporary workaround. The two new settings and the new error code are proposals that are not in the spec, and they are marked as such in `config.py`. The functions are short: `receive` is 11 lines, `_limit` 17 and `file_limit` 5. I checked the PR for the listed problems:
- No hardcoded values: the limits are settings read on each request, and the margin is the named constant `MULTIPART_MARGIN`.
- No duplicate code: the routes share one decorator instead of checking sizes themselves, and the services keep their own per-file checks.
- No dead code: after the response has started, the middleware stops checking, because a 413 can no longer be sent (`test_nothing_is_refused_once_the_response_has_started`).

This work is in `app/api/` because it is HTTP-only code shared by every router, like `rate_limit.py`. It belongs to the request validation in the routers box of the system architecture diagram, and in the DFDs to the upload rejections (3.2 Validate upload, flow 6 "Upload rejection (no attempt used)", and 5.3 Upload clue audio). The DFDs are unchanged.

**Tests:**
- Happy path: `test_a_body_at_the_limit_is_read` and `test_a_file_at_the_route_limit_is_read` (parametrised over every file route).
- Abnormal: `test_a_body_without_a_content_length_over_the_limit_is_413` (chunked), `test_a_body_is_refused_one_chunk_past_the_limit` (including a Content-Length of `²`), and `test_a_multipart_body_to_a_route_without_a_file_gets_the_request_limit`.
- Negative: `test_a_body_over_the_limit_is_413_even_without_a_token`, `test_a_file_over_the_route_limit_and_margin_is_413` and `test_a_declared_length_over_the_limit_is_refused_before_any_is_read`. `test_every_route_that_takes_a_file_is_checked_above` fails if a new upload route is added without a test.
- The 22 tests in `tests/backend/test_request_body_limit.py` are mostly integration tests through HTTP to the real app. Four are unit tests that drive the middleware with fake ASGI messages, and two inspect the route table. One test in `test_config.py` checks the defaults.
- Regression: see the run on `main` at the end of this log. The PR changes 9 files, +467/-13.

## For PR [#487](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/487): `photo_attempts` table

A10 says "an upload repeated with the same Idempotency-Key never uses an extra attempt", and the spec's Stage 2 keeps one record per upload: its reserved attempt, the OCR result and the stored response. When a student's phone loses its connection and sends the same photo again, the server needs that record to answer with the first result.

Therefore, I implemented the `PhotoAttempt` model (`app/models/verification.py`), the `PhotoAttemptStatus` enum (`processing`, `done`, `error`) and its migration, so that every upload is recorded and a repeated key can be found. The spec's columns are there, with named CHECKs (status, result, a result exactly when `done`, confidence 0 to 1, `processing_ms >= 0`, `attempt_no >= 1`, SHA-256 format and key format). It has three partial unique indexes: an attempt number once per location, a key once per location, and at most one `processing` row per location.

When the code was reviewed, it was noticed that:
- The first design freed a failed attempt's number by setting `attempt_no` to NULL, which lost the history and let a retry reuse the old row. Therefore, the two unique keys became partial indexes `WHERE status <> 'error'`: an `error` row keeps its number and key, and a retry inserts a new row, so `created_at` is always the start of that row's own OCR run.
- The key had no format check. Therefore, a CHECK limits it to 1-128 visible ASCII characters, the pattern that #492's route header also uses.
- Two tests checked nothing new: one tested NULL columns, and one only showed that two locations have separate attempt numbers (the shuffle rule is tested in #488). Therefore, they were removed. The migration was moved to revise #481's migration, which merged first, so the project keeps one Alembic head.

The PR does not contain a temporary workaround, and nothing writes the table yet (#488 does). The partial indexes and the key format are proposals beyond the spec's table, listed in the model's docstring for the team to confirm. I checked the PR for the listed problems:
- No hardcoded values: the CHECKs are built from the enums with `in_check`. The upper limit of `attempt_no` is the `max_photo_attempts` setting, so it is not in the database.
- No duplicate code: the photo test game and location are shared in `tests/backend/verification_fixtures.py` instead of being copied into each test file.
- No dead code: the `phash` column is unused until the similar-photo check (A28), but it is a spec column.

This work is in `app/models/verification.py`, a new module because each component's tables have their own module and verification had none. It is D6 Photo Attempts in the photo verification DFD. The DFD already showed D6, so it is unchanged.

**Tests:**
- Happy path: `test_a_finished_attempt_keeps_its_result` and `test_raw_sql_inserts_get_the_server_defaults`.
- Abnormal: `test_error_attempts_keep_their_number_and_key_but_release_them`, `test_finished_attempts_do_not_block_a_new_reading` and `test_keys_are_scoped_to_one_location_and_may_be_missing`.
- Negative: every constraint has an `IntegrityError` test, for example `test_an_attempt_number_is_used_once_per_location`, `test_a_location_reads_one_photo_at_a_time`, `test_attempt_values_stay_in_range` and `test_an_attempt_belongs_to_a_real_location`.
- The 29 tests in `tests/backend/test_verification_schema.py` are integration tests against a real PostgreSQL database. On `main` after the merge, `alembic check` finds no difference between the models and the migrations. The PR changes 7 files, +481/-4.

## For PR [#488](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/488): replays and reserving attempts

The spec (Stage 2, "Retries and concurrency" and "Stale OCR runs") says that an upload with a known key returns its first result "before any status or attempt validation", and that a new upload reserves its attempt before OCR. A run left `processing` (for example after a restart) must be treated as an error the next time it is read, so the student is not blocked.

Therefore, I implemented `app/verification/attempts.py` with `find_replay` and `reserve_attempt`, so that a retry never uses a second attempt and two uploads can never take the same one:
- `find_replay` looks the key up across the whole game, shuffled locations included, because after a MATCH the game has already moved on. It returns the finished attempt, or 422 `IDEMPOTENCY_KEY_REUSED` for another file, or 409 `UPLOAD_IN_PROGRESS` with `Retry-After: 2`.
- `reserve_attempt` releases a stale run, saves the re-encoded photo and inserts the `processing` row as attempt `attempts_used + 1`.

The new setting `PHOTO_PROCESSING_TIMEOUT_SECONDS` (120, from the spec's Configuration table) is in `config.py`.

When the code was reviewed, it was noticed that:
- The app's sessions do not autoflush, so a stale run released without a flush was read back as `processing` by a later query. Therefore, `_release_if_stale` flushes, and its test runs with autoflush off and reads the status back with SQL.
- The photo was saved before its row was inserted, so a row the database refused left a file behind. Therefore, the row is flushed first, and `test_a_row_the_database_refuses_leaves_no_photo_file` checks it.

The PR does not contain a temporary workaround: no route calls these functions yet, because #491 and #492 do (stacked PRs, said in the PR). The functions are short: `find_replay` is 23 lines (most of it one query), `reserve_attempt` 24 and `_release_if_stale` 8. I checked the PR for the listed problems:
- No hardcoded values: the timeout is the setting, and `Retry-After` is the named constant `UPLOAD_RETRY_AFTER_SECONDS` (2, from the spec).
- No duplicate code: both functions share `_release_if_stale` and `_upload_in_progress`.
- Each rule was broken on purpose, one at a time (18 changes), and a test failed each time.

This work is in `app/verification/attempts.py` because verification owns the attempt records (D6). It belongs to process 3.1 Check idempotency (flows 1 to 4: photo upload, existing attempt, replayed result, new upload) and flow 7 Reserved attempt. The DFD is unchanged.

**Tests:**
- Happy path: `test_a_finished_upload_is_replayed_whatever_its_location_became` and `test_a_new_upload_saves_the_photo_and_reserves_the_next_attempt`.
- Abnormal: `test_a_run_past_the_timeout_is_released_and_the_upload_goes_on`, `test_a_stale_run_frees_the_location_and_its_attempt_number`, `test_a_failed_run_can_be_retried_with_its_key` and `test_a_photo_of_a_shuffled_out_location_does_not_block_the_new_one`.
- Negative: `test_the_key_with_another_file_is_refused`, `test_a_key_still_being_read_is_refused_with_retry_after`, `test_a_photo_still_being_read_blocks_the_location` and `test_neither_function_commits`.
- The 22 tests in `tests/backend/test_photo_attempts.py` are integration tests against PostgreSQL, with a temporary media folder. The PR changes 5 files, +484/-0.

## For PR [#490](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/490): recording OCR results

The spec says that "the worker only writes its result if the row still belongs to that run", and that a late result from a run that already timed out is discarded. A server error releases the attempt, so it is not counted.

Therefore, I implemented `read_sign` (OCR and the decision, with the raw text and the time taken) in `verify.py`, and `record_result`, `save_response` and `discard` in `attempts.py`, so that only the run that owns an attempt can finish it. `record_result` writes the result only while the row is still `processing` with the run's `job_id` and inside the timeout. `save_response` stores the body a replay returns. `discard` marks the attempt `error`.

When the code was reviewed, it was noticed that:
- `ocr_raw_text` stored one box per line, which suggested the decision could be replayed from it, although the confidences are not kept. Therefore, it is now one line per OCR read and is documented as a record only.
- `SignReading` lived in `verify.py`, so importing `attempts` also loaded OpenCV and NumPy. Therefore, it moved to `matching.py`.
- The timeout test used fixed ages. Therefore, it now derives them from the setting.

The PR does not contain a temporary workaround. The functions are short: `record_result` is 12 lines, `discard` 4 and `read_sign` 10. I checked the PR for the listed problems:
- No duplicate code: `record_result` and `discard` share `_locked_run`, and `verify_photo` now calls `read_sign` instead of repeating it.
- No dead code: the job_id check is kept although a retry always inserts a new row, because the spec names it. This is said in the PR.

This work is in `app/verification/` because verification owns OCR and the attempt records. It belongs to processes 3.4 Extract sign text and 3.5 Apply decision table, and to flow 19 Attempt result into D6. The DFD is unchanged.

**Tests:**
- Happy path: `test_a_result_is_written_to_its_attempt`, `test_a_replay_finds_the_stored_response`, and `test_the_reading_keeps_every_box_of_every_read` in `test_verify_photo.py`.
- Abnormal: `test_a_result_arriving_after_the_timeout_is_dropped` and `test_a_discarded_attempt_frees_its_number_and_key`.
- Negative: `test_a_result_is_dropped_once_the_attempt_is_not_the_runs`, `test_discard_leaves_an_attempt_the_run_no_longer_owns`, `test_the_attempt_is_locked_before_it_is_changed` and `test_nothing_commits`.
- The 15 tests in `tests/backend/test_photo_attempt_results.py` are integration tests against PostgreSQL. The ones in `test_verify_photo.py` are unit tests with a fake OCR reader (13 in the file). The PR changes 5 files, +436/-34.

## For PR [#491](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/491): the game's first photo phase

For the two transactions, the game must lock the student's game, check whether the upload is a replay, check the location and reserve the attempt, all before OCR. It must also be able to release that attempt if anything fails later.

Therefore, I implemented `begin_photo` and `release_photo` in `app/game/photo.py`, so that the route can run phase 1 as one call and commit it before OCR. With a key, `begin_photo` locks the user and the game in any state (`lock_game`, split out of `lock_open_game`) and calls `find_replay` before any state check, so an upload is replayed even after its game ended. A new upload goes through the same checks as before and gets its attempt reserved. Game reaches verification only through `verification.interface`.

When the code was reviewed, it was noticed that:
- The first version gave the route game's building blocks (`lock_photo_game`, `lock_photographed_location`, `apply_photo_result`) to wire together itself, against the rule in issue #464 that game owns the photo flow and the route only calls it. Therefore, I reshaped it into phases: game owns the lock order, the replay rule and which result counts, and the route calls each phase once. `apply_photo_result`'s `ValueError` check could never fail, so it was dropped with its test.
- In the second review, it was noticed that the phases were imported from `game.photo` instead of `game.interface`, and that the test helpers were copied. Therefore, the phases are exported from `game.interface`, and the shared game, clock, JPEG and `refused` helpers moved into `verification_fixtures.py`. The file's SHA-256 is now computed once, and the stack was rebased onto `main` instead of merged.

The PR does not contain a temporary workaround. `lock_photo_location` and `finish_photo_location` stay because the route on `main` still uses them until #492. The functions are short: `begin_photo` is 16 lines, `release_photo` 1 and `lock_game` 9. I checked the PR for the listed problems:
- No duplicate code: `lock_open_game` is now `lock_game` plus the expiry and open checks, so the game lookup is written once.
- No unnecessary nesting: the replay returns early, and the new upload follows in a straight line.

This work is in `app/game/photo.py` because game owns every change to the game and its locations (decided in review). It belongs to process 2.6 Finish location in the game DFD, with flow 21 from verification. The data flows are unchanged. Only who calls whom changed, which a DFD does not show, so the DFD is unchanged.

**Tests:**
- Happy path: `test_a_new_upload_locks_in_order_and_reserves_the_next_attempt` (user, then game, then location).
- Abnormal: `test_a_key_with_a_result_is_replayed_in_any_game_state_and_changes_nothing` (active, paused, completed, abandoned, idle) and `test_a_released_attempt_frees_its_number_and_key_and_no_phase_commits`.
- Negative: `test_a_new_upload_is_refused_unless_the_game_is_active_and_writes_no_attempt` (with and without a new key) and `test_another_students_game_is_not_found_even_with_its_key_and_file`.
- These are integration tests in `tests/backend/test_photo_phases.py` (new, shared with #510: 29 tests on `main`). The PR changes 8 files, +401/-97.

## For PR [#510](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/510): the game's second photo phase

After OCR, a result must be counted once: a MATCH completes the location with 100 points, and the 6th attempt without one fails it with 0 (A10 Test Cases 1 and 2). The student gets the feedback phrases, the next clue or the game summary. A result for a location that was shuffled away during OCR must be dropped (A9).

Therefore, I implemented `finish_photo` in `app/game/photo.py`, so that phase 2 is one call. It locks the photographed location again by id, writes the result to its attempt with `record_result` before counting it, scores the location, moves on, and builds the feedback phrases (`VERIFY_EXHAUSTED` alone on a failed location, then `SESSION_COMPLETE`) and the summary. Its answers are 409 `STATE_CHANGED` for a shuffled location and 503 `OCR_BUSY` for a run past the timeout. The route passes a `respond(outcome)` function that turns the outcome into the JSON body, because the response models live in `api/v1`, which game may not import. `finish_photo` stores the body for replays.

When the code was reviewed, it was noticed that:
- The docstrings of `record_result` and `discard` said the caller commits, while the route rolls back phase 2 on a refusal. Therefore, they now allow a rollback followed by `discard` in a new transaction.
- The refusal test did not run the real rollback. Therefore, it runs phase 2 in a savepoint, rolls it back, calls `release_photo`, and checks that the attempt ends `error`, nothing is counted, and only the 503 has `Retry-After`.
- In #492's review, it was suggested to read and hash the file before taking any lock, so no lock waits on the upload. Therefore, `begin_photo` reads it first, and a refused file is still raised where it was checked before.

The PR does not contain a temporary workaround. `STATE_CHANGED` and `OCR_BUSY` for a dropped result are marked as proposals (the spec only says the result is dropped). The functions are short: `finish_photo` is 20 lines, `_feedback_codes` 7 and `_count_result` 24. I checked the PR for the listed problems:
- No hardcoded values: the attempt limit is `max_photo_attempts`, and `OCR_RETRY_AFTER_SECONDS` is a named constant.
- No duplicate code: `finish_photo_location` and `finish_photo` share `_lock_photographed_location` and `_count_result`.
- Each rule was broken on purpose (14 changes), and a test failed each time.

This work is in `app/game/photo.py`, next to phase 1. It belongs to 2.6 Finish location (flows 21 Photo result and 22 Engagement update, next clue). The DFD is unchanged.

**Tests:**
- Happy path: `test_a_result_is_written_to_its_attempt_counted_and_its_response_stored`.
- Abnormal: `test_the_feedback_phrases_and_the_summary_follow_the_result` (a miss, the 6th miss, a match at the last location, the last attempt at the last location).
- Negative: `test_a_result_the_game_cant_take_is_refused_and_counts_nothing` (shuffled during OCR, past the timeout, game quit) and `test_with_a_key_a_refused_file_is_raised_before_the_game_state_is_checked`.
- These are integration tests in `tests/backend/test_photo_phases.py`. The PR changes 5 files, +338/-46.

## For PR [#492](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/492): the two-phase photo route with Idempotency-Key

This completes A10 Test Case 3 over HTTP. A student whose upload timed out sends the same photo again with the same `Idempotency-Key` header and gets the first response back, without using an attempt, even after the location or the game has finished. While OCR runs (about 3.6 s per photo in the OCR spike), the student must still be able to pause, shuffle or quit.

Therefore, I rebuilt `POST /api/v1/games/{id}/verification/photo` (`uploadPhoto`) in `app/api/v1/verification.py` on the two phases, so that no database lock is held during OCR. It runs `begin_photo`, commits, runs `read_sign` outside any transaction, then runs `finish_photo` and commits. A replay returns the stored body. If OCR or phase 2 fails, the route rolls back, releases the attempt in a new transaction and re-raises. The optional `Idempotency-Key` header is checked against the table's pattern (422 for a malformed key).

When the code was reviewed, it was noticed that:
- The branch had a merge commit that pulled in the old #491. Therefore, it was rebuilt as one commit on #510, with no merge.
- The route still wired game's and verification's building blocks itself (#464). Therefore, it now calls only the phases and `read_sign`, and the feedback codes and the summary moved into `finish_photo`.
- The in-progress test ran three keys, but which keys are refused is `reserve_attempt`'s rule, already tested in #488. Therefore, it is now one case.
- The photo integrity checks (DFD process 3.6) were in none of the PRs. They are left to the similar-photo work (issue #66, A28), which the PR links.
- Non-blocking: the tests used bare status numbers (now `HTTPStatus`), and the file is now read before any lock (done in #510).

The PR does not contain a temporary workaround. Two parts are still to come and are linked in the PR: the OCR queue (at most 2 reads at once, 503 `OCR_BUSY`), which is the next PR in the stack, and fresh audio links in a replay. Until then, a replay returns the stored body as it is, and the route's description says to fetch current-location for a new clue link. After this PR, `verify_photo` and `finish_photo_location` have no caller. The next refactor PR in the stack removes them, as the PR says. The functions are short: `upload_photo` is 12 lines, `_release` 3, and `_response_body` 29 (one model built field by field). I checked the PR for the listed problems:
- No hardcoded values: the key pattern is `IDEMPOTENCY_KEY_PATTERN`, shared with the table's CHECK, and the file limit is the setting.
- No duplicate code: the route now imports only `game.interface` and `verification.interface`.

This work is in the existing `app/api/v1/verification.py`, the photo router. It is the entry to the photo verification DFD (flow 1 Photo upload, flow 3 Replayed result, flow 23 Verification result), which already showed these flows. The DFD is unchanged.

**Tests:**
- Happy path: `test_a_repeated_key_returns_the_first_response_and_uses_no_attempt` (parametrised: the game moved on, the game completed, the 6th miss). `test_a_photo_of_the_right_sign_completes_the_location` (TC1) now also checks the `done` attempt row, its stored response, and that the stored photo has no EXIF. The existing tests now count the route's commits: two for an upload, one for a replay.
- Abnormal: `test_the_attempt_is_committed_before_the_photo_is_read` and `test_a_server_error_releases_the_attempt` (in OCR and after counting; the key can be used again).
- Negative: `test_a_result_is_dropped_when_the_location_changed_during_ocr` (shuffle 409, quit 409, past the timeout 503), `test_an_upload_while_a_photo_of_the_location_is_read_is_refused` and `test_a_malformed_key_is_refused`.
- The 25 tests in `tests/backend/test_photo_api.py` (12 before) are integration tests over HTTP with PostgreSQL, a fake OCR reader and a temporary media folder. The PR changes 5 files, +352/-99.

## Regression runs

I ran the full CI set on two commits: the merge commit of #510 (`c545455`, `main` before #492) and #492's head (`5f79f6f`). #492's merge (`a37d371`) has the same files as `5f79f6f`, so the second run covers `main` with all seven PRs. On both, `ruff check`, `ruff format --check` (271 files), `mypy` (strict, 107 source files) and `dep_graph.py --check` (103 modules, all rules pass) succeed. The full suite gives 2266 passed and 9 skipped on `c545455`, and 2279 passed and 9 skipped on `5f79f6f`. The difference is #492's 13 new route tests. So none of the seven PRs broke anything else.
