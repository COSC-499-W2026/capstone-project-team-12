# Week 13 Individual Logs
## Eddy Tian

(Nov. 30th - Dec. 6th)

Tasks Completed:
This week I finished the photo route of requirement A10 with the spec's OCR queue and race tests, covered A18 with acceptance tests, replaced the photo-deletion stub that account deletion (A21) calls, added the purge-media job, and added the A29 `audio_reports` table. Eleven PRs:
- **Photo clean-up**, in #493 (the replaced one-call photo steps removed) and #494 (shared photo test fixtures).
- **OCR queue**, in #495 (the queue), #496 (the route reads photos through it) and #537 (deadlines for queue places).
- **Photo race tests**, in #497.
- **Difficulty levels (A18)**, in #498 (described in the API) and #499 (acceptance tests).
- **Deleting photos**, in #541 (with the student's account) and #563 (the purge-media job).
- **`audio_reports` table (A29)**, in #567.

Merge commits on `main`: #493 `b1351b2`, #494 `e4198cb`, #495 `8466577` (squashed), #496 `933b5f1`, #497 `62ca07f`, #498 `24eaf14`, #499 `65f28e8`, #537 `22fe6a0`, #541 `d13659b`, #563 `0631d4f`, #567 `8d9d0e8`. #496 builds on #495, and #563 builds on #541.

## For PR [#493](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/493): removing the replaced photo steps

Last week's #492 moved the photo route (A10) onto two phases, `begin_photo` and `finish_photo`. That left `verify_photo` and `finish_photo_location` with no caller, as #492 said.

Therefore, I removed both functions, so that only the code the route runs is left. Their rules (scoring, the shuffled-location check) are now documented on `_count_result` and `_lock_photographed_location`, which the phases use. The tests that called the old steps now go through `begin_photo` and `finish_photo` as the route does. When the code was reviewed, it was noticed that one test repeated a completed-game check made elsewhere, so it was dropped.

There is no temporary workaround. `lock_photo_location` stays because `begin_photo` calls it. The PR removes dead code (net -155 lines). The work is in `game/photo.py` and `verification/verify.py`, processes 2.6 Finish location and 3.5 Apply decision table. The DFD is unchanged.

**Tests:**
- Happy path: `test_a_match_completes_the_location_scores_it_and_moves_on` (now through both phases).
- Abnormal: `test_a_paused_game_takes_the_result_and_stays_paused` (the pause now happens while OCR runs).
- Negative: `test_a_refused_file_uses_no_attempt` now runs with and without a key. The lock-order and refusal tests of the old steps were removed, because `test_photo_phases.py` already covers them for the phases.
- Integration tests with PostgreSQL in `tests/backend/`: `test_photo_game.py` 26 to 12 tests, `test_verify_photo.py` 13 to 11, `test_photo_api.py` 25 to 28. The PR changes 6 files, +123/-278.

## For PR [#494](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/494): shared photo test fixtures

The queue and race tests (#496, #497) need the same committed game, fake OCR and upload helpers as `test_photo_api.py`, which kept them private and had its own copy of `verifying_game`.

Therefore, I moved them into `tests/backend/verification_fixtures.py` (`saved_game`, `send_photo`, `ocr_reads`, `location_at`, `attempts_of`), and `verifying_game` got a `status` argument, so that every photo test file builds its game and sends its photo the same way. When the code was reviewed, it was noticed that `saved_game` took an argument nothing used, and that a test passed a value `verifying_game` already sets by default. Both were removed.

This PR changes only tests (3 files, +172/-174), so it has no DFD process. The 28 tests in `test_photo_api.py` still pass, with the same count.

## For PR [#495](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/495): the OCR queue

The spec (Stage 2, step 6) says: "At most 2 OCR jobs run at once; if 10 are already waiting, return 503 OCR_BUSY with Retry-After", and an OCR_BUSY upload uses no attempt.

Therefore, I implemented `app/verification/ocr_queue.py`, so that the server never reads more than 2 photos at once. `OcrQueue.place()` gives an upload one of 12 places (2 reading, 10 waiting) or raises 503 OCR_BUSY. `OcrPlace.read` waits for one of the 2 reading slots and runs the OCR in it. The process has one queue, made at import (`get_ocr_queue`), which is correct because the API runs one process (spec). Three choices are marked as proposals in the docstring: a slot covers both OCR reads of one photo, a waiting upload gives up after the caller's wait time, and Retry-After is 5 seconds. 

There is no temporary workaround: nothing calls the queue until #496 (stacked, said in the PR). The functions are short: `read` is 6 lines, `place` 9 and `ocr_busy` 3. I checked the PR for the listed problems:
- No hardcoded values: the spec's limits are the named constants `MAX_RUNNING_READS`, `MAX_WAITING_READS` and `OCR_RETRY_AFTER_SECONDS`.
- Thread safety: the places are counted under a lock, and a place is given back in `finally`, also when OCR fails.

This work is in `app/verification/` because verification owns OCR. It is process 3.4 Extract sign text, with flow 14 OCR busy notice, which the DFD already showed. The DFD is unchanged.

**Tests:**
- Happy path: `test_two_photos_are_read_at_once_and_a_third_waits_for_a_slot`.
- Abnormal: `test_a_place_and_its_slot_are_given_back_when_the_read_fails` and `test_an_upload_that_gets_no_slot_in_time_gives_up_without_reading`.
- Negative: `test_with_two_photos_read_and_ten_waiting_the_next_upload_is_busy` and `test_a_busy_upload_gives_back_no_place_it_never_had`.
- The 6 tests in `tests/backend/test_ocr_queue.py` are unit tests with real threads and no database. The PR changes 2 files, +247/-0.

## For PR [#496](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/496): reading photos through the OCR queue

The queue from #495 must be used by the photo route (`POST /games/{id}/verification/photo`), and an upload refused with OCR_BUSY must use no attempt and save no photo.

Therefore, I changed `begin_photo` to take a queue place after every check and the re-encoding, but before the attempt is reserved, so that a replay or a refused file never gets OCR_BUSY and a busy upload changes nothing. The new `read_photo_sign` (exported from `game.interface`) reads the photo in a slot outside any transaction and gives the place back. An upload waits for a slot only until its attempt's processing timeout, because its result would be dropped after that. If the wait fails, the route releases the attempt, as for any other failure.

When the code was reviewed, it was noticed that a test took `finish_photo` from the route module instead of `game.interface`, and that the helper which holds a slot ran two calls inside one lambda. The test now imports from `game.interface`, and the helper is a named function.

There is no temporary workaround. The functions are short: `begin_photo` is 21 lines and `read_photo_sign` 5. I checked the PR for the listed problems:
- No duplicate code: game's own 503 for a late result now uses verification's `ocr_busy`, so Retry-After is defined once.
- Dependency rules: game reaches the queue only through `verification.interface`.

This work is in `game/photo.py`, because game owns the photo flow (#464), and in the photo router. It is process 3.4 with flow 14. The DFD is unchanged.

**Tests:**
- Happy path: `test_the_photo_is_read_in_a_reading_slot` and `test_the_place_is_given_back_before_the_result_is_counted`.
- Abnormal: `test_a_repeated_key_is_answered_while_the_queue_is_full`, `test_an_upload_refused_after_taking_its_place_gives_it_back` and `test_an_upload_still_waiting_at_the_timeout_gives_up_and_its_release_is_committed`.
- Negative: `test_a_photo_sent_while_the_queue_is_full_is_busy_and_uses_no_attempt` and `test_a_refusal_comes_before_a_full_queue`.
- The 10 tests in `tests/backend/test_photo_queue_api.py` are integration tests over HTTP with PostgreSQL and a queue with one place. The PR changes 9 files, +355/-41.

## For PR [#497](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/497): photo race tests

The spec's Testing section asks that "repeated or concurrent photo uploads never double-count attempts or points ... late OCR results are discarded". The A8 and A9 notes add that a paused game still takes a result and a shuffled location never does.

Therefore, I wrote `tests/backend/test_photo_races.py`, so that these races are tested against real PostgreSQL with each request in its own thread. Each request uses the app's own sessions, so the route's two transactions commit as in production. The tests set the order instead of relying on timing: every fake OCR read waits until the test lets it finish, and a request can be stopped with its locks held. The existing `run_together` helper was not used, because it commits each job once and orders jobs by delays, while the photo route commits twice. Rows the requests commit are deleted after each test.

This PR changes only tests (1 file, +397), so no code or DFD changes. All 7 tests are integration tests:
- Happy path: `test_a_photo_read_during_a_pause_counts`.
- Abnormal: `test_two_uploads_at_once_read_one_photo_and_count_it_once` (same key, another key, no key).
- Negative: `test_the_late_result_of_a_timed_out_read_is_dropped` and `test_a_result_that_meets_a_shuffle_or_reset_is_dropped_without_a_deadlock` (shuffle, reset).

## For PR [#498](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/498): describing the difficulty levels

A18 lets a student choose basic, advancing or challenging when a game starts. The API document showed the `Difficulty` values only as 1, 2 and 3.

Therefore, I wrote a docstring for the `Difficulty` enum in `app/models/enums.py`, so that the OpenAPI schema explains each level: Basic keeps all 5 locations in one building and the clue says the room number, Advancing gives directions to the room, and Challenging tells a short story about it. 

The PR changes one docstring (+10/-3) and no behaviour, so it adds no tests. #499's tests cover the levels. It belongs to process 2.1 Start session. The DFD is unchanged.

## For PR [#499](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/499): difficulty acceptance tests

A18 Test Case 1: "every clue in the session is the recording for that difficulty and language". Test Case 2: "Invalid difficulty option selected (e.g., 4) is rejected with 422".

Therefore, I wrote `tests/backend/test_difficulty_levels.py`, so that both test cases are checked over HTTP. The content has the same 30 locations in every difficulty of two languages, and the games are played in Korean rather than the fixtures' default Japanese. A clue of the wrong difficulty or language, or a fallback to the default, would therefore show.

When the code was reviewed, it was noticed that two checks were repeated: a clue saved at difficulty 4 (already in `test_content_locations_api.py`) and a game started at difficulty 4 (also in `test_start_game_api.py`). One copy of each was kept. The file also had its own copy of the `LIVE` filter, which now comes from `app.game.progress`, and bare status numbers, now `HTTPStatus`.

This PR changes only tests (2 files, +189/-1). It tests processes 2.1 Start session, 2.2 Serve current location and 2.5 Control session. The DFD is unchanged.

**Tests** (12 integration tests):
- Happy path: `test_a_game_plays_the_clues_of_the_difficulty_picked` (each level) and `test_a_class_game_plays_the_class_language_at_the_difficulty_picked`.
- Abnormal: `test_a_shuffle_and_a_reset_keep_the_difficulty` (each level).
- Negative: `test_a_difficulty_other_than_1_2_or_3_is_422_and_starts_no_game` (4, 0, -1, "basic", none).

## For PR [#537](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/537): deadlines for OCR queue places

After #496 the queue had two gaps. A read could start with only seconds left before its attempt timed out, so a slot was spent on a result that would be dropped. Also, if `begin_photo`'s commit failed, the route never got the upload, so its place stayed taken until garbage collection, and 12 such places would make every upload OCR_BUSY.

Therefore, I gave each place a deadline, the moment its attempt times out, so that the queue never waits on an upload whose result cannot count. A read starts only while `PHOTO_READ_SECONDS` (6) are left. A place whose upload never started to read stops counting at its deadline, but a place being read still counts, so the queue never holds more than the spec's 2 + 10.

When the code was reviewed, it was noticed that:
- A processing timeout of 6 seconds or less would make every upload OCR_BUSY. Therefore, `Settings` refuses one at startup.
- Game held the queue's internals (the place, its `ExitStack` and the deadline). Therefore, verification now gives game a `PhotoTicket` (`admit_photo`), and game only calls `read_sign` or `close` on it.
- A route test repeated the unit test of the read deadline, so it was dropped.

There is no temporary workaround. `PHOTO_READ_SECONDS` is marked as a proposal (the spec's target for verifying a photo). The functions are short: `admit_photo` is 4 lines, `OcrPlace.read` 8, `OcrQueue.place` 12 and `counts_at` 1. This work is in `verification/ocr_queue.py` (process 3.4), plus `config.py` and `game/photo.py`. The DFD is unchanged.

**Tests:**
- Happy path: `test_a_place_being_read_still_counts_past_its_deadline`.
- Abnormal: `test_a_place_never_given_back_stops_counting_at_its_deadline` and `test_a_place_left_by_a_failed_first_commit_stops_counting_when_its_attempt_times_out` (over HTTP).
- Negative: `test_a_read_starts_only_while_it_can_end_before_the_deadline`, `test_giving_back_a_place_past_its_deadline_frees_no_other_place` and `test_photo_processing_timeout_leaves_time_to_read_a_photo` (6 refused, 7 allowed).
- `test_ocr_queue.py` grew from 6 to 10 unit tests with a fake clock, and `test_config.py` from 55 to 57. `test_photo_queue_api.py` keeps 10 integration tests. The PR changes 9 files, +315/-129.

## For PR [#541](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/541): deleting a student's photos with their account

A21 Test Case 1 says that a deletion "removes photos". Account anonymisation (#460) already called `verification.interface.delete_user_photos`, but that function was a stub that did nothing.

Therefore, I implemented `delete_user_photos` in the new `app/verification/purge.py`, so that deleting an account deletes the student's photos. It locks the student's attempts, releases any still `processing`, deletes each file from media storage and clears the photo path, OCR text, hash and stored response. The result, confidence, candidate and processing time stay for the statistics (spec, Privacy). The sign-in check reads the account without a lock, so an upload could still save a photo after the deletion. To prevent this, the photo phases now lock the user with `lock_active_user` (403 ACCOUNT_DISABLED).

When the code was reviewed, it was noticed that:
- The active-account check was written twice, in `game/photo.py` and in `create_class`. Therefore, both now use one `lock_active_user` in `services/locks.py`, and the stored-photo test fixture moved to `verification_fixtures.py`.
- Two deletions could deadlock. Therefore, attempts are locked in id order.
- The race test covered only an upload with a key. Therefore, it also runs without one, and repeated checks were dropped.

There is no temporary workaround. Releasing a running attempt is marked as a proposal. The functions are short: `delete_user_photos` is 13 lines, `_clear_photos` 9 and `lock_active_user` 4. This work is in `app/verification/` because verification owns D6. It is the D6 and D8 part of process 1.9 Anonymise account, which the DFD already showed. The DFD is unchanged.

**Tests:**
- Happy path: `test_every_photo_of_the_student_is_deleted_and_the_statistics_stay`, and `test_deleting_a_student_deletes_their_photos` through the admin route.
- Abnormal: `test_an_attempt_still_being_read_is_released`.
- Negative: `test_an_upload_that_meets_an_account_deletion_saves_no_photo` (with and without a key) and `test_a_photo_being_read_when_its_account_is_deleted_is_dropped`.
- All are integration tests with PostgreSQL and a temporary media folder: 2 in the new `test_photo_purge.py`, `test_admin_user_delete_api.py` 9 to 10, `test_photo_races.py` 7 to 10. The PR changes 9 files, +345/-41.

## For PR [#563](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/563): the purge-media job

The spec's purge-media job runs daily: "Delete photos older than 90 days and clear their OCR text and hashes; clear response_json 24 h after a location finishes" (issue #94).

Therefore, I implemented `purge_old_photos` and `clear_old_responses` in `purge.py`, the `purge-media` command in `cli.py` and its `crontab` line, so that old photos and stored responses are removed every day. Each batch is 500 rows in one transaction, and rows another transaction holds are skipped (`SKIP LOCKED`), so an upload in progress is left for the next run. The retention is the new setting `PHOTO_RETENTION_DAYS` (90).

When the code was reviewed, it was noticed that:
- Once its stored response is cleared, a repeated Idempotency-Key has nothing to replay, and the first version treated it as a new upload. A photo that had already been counted could then count again. Therefore, `begin_photo` refuses it (409 STATE_CHANGED, "This photo was already counted"), marked as a proposal.
- The first schedule used `CRON_TZ`. It is now written in UTC (`0 10 * * *`), the container's zone, which is 3 AM in Vancouver.

There is no temporary workaround. When a failed or skipped location "finishes" is a proposal in the docstring. The functions are short: `purge_old_photos` is 12 lines, `clear_old_responses` 17, `_finished_at` 10, `_lock_batch` 6 and `_in_batches` 8. I checked the PR for the listed problems:
- No hardcoded values: the retention is a setting, and the spec's fixed 24 h (`RESPONSE_KEPT_FOR`) and the batch size are named constants.
- No duplicate code: both deletions share `_clear_photos`, and both batches share `_lock_batch`.

This work is process 3.7 Purge old photos (flows 24 to 27, D6 and D8), and the architecture diagram already lists purge-media in the scheduler. The diagrams are unchanged.

**Tests:**
- Happy path: `test_a_photo_is_deleted_once_it_is_older_than_the_retention_time` and `test_the_command_clears_everything_due_one_batch_at_a_time`.
- Abnormal: `test_a_response_is_cleared_24_hours_after_its_location_finished` (completed, failed, skipped, shuffled; 23 h and 24 h) and `test_the_job_locks_only_attempts_and_skips_locked_ones`.
- Negative: a photo exactly 90 days old is kept, `test_a_location_still_in_stage_2_keeps_its_responses`, `test_a_repeated_key_after_its_response_was_cleared_is_refused` and `test_a_repeated_key_after_its_photo_was_purged_in_stage_2_is_refused`.
- `test_photo_purge.py` grew from 2 to 21 integration tests with PostgreSQL, and `test_config.py` from 57 to 59. The PR changes 9 files, +464/-32 on top of #541.

## For PR [#567](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/567): the `audio_reports` table

A29 lets students "report a problem with the clue audio or the last feedback phrase", with "one report per student, clip and day". Test Case 2 expects 409 ALREADY_REPORTED for a second report.

Therefore, I implemented the `AudioReport` model in `app/models/content.py`, the `AudioReportReason` and `AudioReportStatus` enums and the migration `9c0505d7103f`, so that reports can be stored and a second one is refused by the database. The table has the spec's `UNIQUE NULLS NOT DISTINCT (user_id, audio_asset_id, feedback_code, language, report_date)` and "exactly one clip" CHECK. It also has named CHECKs for the reason, status, language, feedback code and note. The unique constraint is named by hand because the generated name would exceed PostgreSQL's 63 characters, and the service will match that name to answer 409. 

There is no temporary workaround: no route writes the table yet (the report and review endpoints come next). A non-blank note and "resolved exactly when `resolved_at` and `resolved_by` are set" are marked as proposals. I checked the PR for the listed problems:
- No hardcoded values: the CHECKs are built from the enums with `in_check` and the shared `language_check`.
- No index for the content manager's list yet: a comment explains that reports come a few a day.

This work is in `app/models/content.py` because content owns D4 Content & Audio Reports, which 5.6 writes and 5.5 reads. The DFD and the ER diagram already show the table, so they are unchanged.

**Tests:**
- Happy path: `test_reports_of_a_recording_and_of_a_phrase_are_saved` and `test_raw_sql_inserts_are_open`.
- Abnormal: `test_the_same_clip_can_be_reported_again_the_next_day`, `test_a_student_can_report_the_same_phrase_in_another_language` and `test_a_student_can_report_other_recordings_and_phrases_the_same_day`.
- Negative: `test_a_student_reports_a_clip_once_a_day` (also after the first is resolved), `test_the_daily_limit_covers_every_game_of_the_student_but_no_one_else`, `test_report_values_stay_in_range` and `test_a_report_points_at_real_rows`.
- The 33 tests in `tests/backend/test_audio_report_schema.py` are integration tests against PostgreSQL. `alembic check` finds no difference between the models and the migrations. The PR changes 5 files, +488/-7.

## Regression runs

I ran CI's checks on four commits:
- `main` at `a18c47e`, which has all eight merged PRs: 2422 passed, 9 skipped.
- #541's head `f4da38a`: 2387 passed, 9 skipped.
- #563's head `8778435`, which also contains #541: 2408 passed, 9 skipped.
- #567's head `7a5c1e7`: 2407 passed, 9 skipped.

The totals differ because the PR branches start from older `main` commits. #541, #563 and #567 were rebased onto `main` before they merged, and each merge commit makes exactly the changes of the head that was tested. On all four commits, `ruff check`, `ruff format --check`, `mypy` (strict, for Linux as in CI), `dep_graph.py --check` and `alembic check` pass. So none of the eleven PRs broke anything else.
