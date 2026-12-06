# Week 11 Individual Logs
## Eddy Tian

(Nov. 16th - Nov. 22nd)

Tasks Completed:
This week I finished the back-end pieces of photo verification (requirement A10) that do not need a route or a database table: the photo checks and re-encoding, the OCR reader, and the game's lock and finish steps for a photo result. Nothing is wired to `POST /games/{id}/verification/photo` yet; that route is the next PR. Four PRs, all merged into `main` on Nov. 17th:
- **Photo checks and re-encoding**, in #341, with the review fixes in #342.
- **OCR reader**, in #344: one shared EasyOCR reader and a second, contrast-enhanced copy for a second read.
- **Game side of a photo result**, in #346: lock the location before OCR, finish it after.

Stacking: #342 is on #341 (split from it to keep both under 500 lines), #344 is on #338 (merged in week 10), and #346 is on `main`. #341 needed the Pillow bump from week 10 (#355), which was already merged. Tests were also run on all seven A10 branches merged together, including the three from week 10 (see the end).

All PRs are for A10 ("The system shall receive an image and extract text from it to verify the room sign": text normalised to three letters and three or four digits, a match needs the building letters and OCR confidence of at least 0.60, 6 attempts per location). Test case 1: a photo of the correct sign returns MATCH and completes the location with 100 points. Test case 2: a photo of a different room returns NO_MATCH, and after the 6th failed attempt the location fails.

## For PR [#341](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/341): photo checks and re-encoding, with the review fixes in [#342](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/342)

As part of A10 (spec, Stage 2, steps 2, 3 and 5: "type checked by file signature", "record whether the file carries camera EXIF, then re-encode with Pillow: strip EXIF, fix orientation, resize to max 1600 px", "Enhance: grayscale and auto-contrast"), a student's photo must be checked, made safe and made readable for OCR.

Therefore, in #341 I implemented `app/verification/images.py`:
- `read_photo(upload)` reads the file through `read_upload` (413 over `max_media_file_mb`) and checks the JPEG or PNG file signature (otherwise 415 `UNSUPPORTED_MEDIA_TYPE`); the file name and content type are ignored.
- `prepare_photo(data)` returns `PreparedPhoto(data, enhanced, has_camera_exif)`: it records camera EXIF, turns the photo upright with `Image.Transpose`, shrinks it to at most 1600 px, saves a JPEG with no metadata (the JPEG comment is cleared too), and makes the grayscale auto-contrast copy for OCR. A file that starts like a photo but does not decode, or has too many pixels (checked from the header), is 415.

When the code was reviewed, it was noticed that a bad upload could still cause a 500, or a valid photo could become blank (which would cost a student an attempt). The fixes were split into #342 so that neither PR passes 500 lines:
- A small PNG whose text chunk unpacks past Pillow's limit raised an uncaught `ValueError`. It is now a 415.
- Damaged EXIF (a bad offset, a non-hex text profile, a damaged PNG header giving `SyntaxError`) raised while reading. EXIF that cannot be read now counts as no EXIF, and the photo is still accepted.
- A 16-bit grayscale PNG came out solid white, transparent areas came out black, and palette and 1-bit images turned fine text solid black when shrunk. Now 16-bit is scaled to 8 bits, transparency is put on white, and those modes are converted before shrinking.
- A small PNG near 50 MP could need about 400 MB to read, and the reduced-size JPEG decode never applied to 4:3 photos (a 1600 x 1600 box gives no reduction for 4032 x 3024). Now the photo is shrunk before any full-size copy, the JPEG is decoded at the fitted size (2016 x 1512), and the limit is the new setting `max_photo_megapixels` (default 25; the spec gives no value, so this is proposed in the PR).

I reproduced the four bugs on Pillow 12.3.0 before fixing them, and each fix has a test that fails if the fix is removed. #341 also declares `pillow` in `pyproject.toml`, where the later commit raises the minimum to 13.0 (see #355 in the week 10 log).

No temporary workaround: until the route PR nothing calls these functions, so no student meets the gaps that #342 fixes if the two merge in order. Function lengths: `read_photo` 9 lines, `prepare_photo` 13, the helpers 2 to 11. Checklist: the size limits are settings (`max_media_file_mb`, `max_photo_megapixels`) and the 1600 px edge and JPEG quality are named constants; no duplicate code except 3 lines of size checking that `read_photo` shares with `read_audio_file` (left alone on purpose, since sharing them means changing content code in a photo PR, as the PR says); no dead code. The module is in `app/verification/` and is DFD 3.2 (validate upload) and 3.3 (re-encode photo); the DFD does not change.

**Tests:**
- Happy path: `test_a_jpeg_or_png_photo_is_stored_as_a_jpeg_of_the_same_size`, `test_the_photo_is_turned_upright_from_its_exif_orientation`, `test_exif_and_comments_are_not_stored`.
- Abnormal: `test_a_damaged_exif_tag_does_not_stop_the_photo`, `test_exif_that_cannot_be_read_counts_as_none`, `test_a_png_keeps_its_tones_and_transparency_is_white`, `test_a_large_jpeg_is_decoded_at_a_smaller_scale`.
- Negative: `test_a_file_that_is_not_a_jpeg_or_png_is_rejected`, `test_a_file_that_starts_like_a_photo_but_does_not_decode_is_rejected`, `test_a_small_file_declaring_a_huge_image_is_rejected`, `test_a_photo_at_the_size_limit_is_read_and_one_byte_more_is_not`.
- They are unit tests in `tests/backend/test_photo_images.py`, with every image made by Pillow inside the test (43 tests in #341, 58 after #342's 15 new ones), plus 2 setting tests in `test_config.py` (#342).
- On the PR branches the full suite gave 1517 passed, 6 skipped (#341) and 1534 passed, 6 skipped (#342), with `images.py` at 100%. I broke each rule on purpose: 20 of 22 changes failed a test in #341, and 29 of 32 in #342 (the ones that did not, the JPEG quality and some rounding in the decode size, have no visible behaviour). #341 changes 3 files, +375/-0; #342 changes 4 files, +206/-29.

## For PR [#344](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/344): the OCR reader

As part of A10 (spec, Stage 2, step 6: "OCR with EasyOCR (restricted character set: digits, A-Z, space, hyphen) in the thread pool"), the server needs to read text from the grayscale photo that `prepare_photo` makes.

Therefore, I implemented `app/verification/ocr.py`: `read_text(image) -> list[TextBox]` (restricted to digits, A-Z, space and hyphen, confidence as a plain float) and `local_contrast(image)`, a CLAHE copy of the photo for a second read when the first one does not match. One EasyOCR reader is shared by the process (built on first use, `gpu=False, download_enabled=False`, behind a lock so two uploads after a restart build one reader of about 850 MiB, not two). `easyocr` is imported inside the loader, because importing it takes about 3 s (it loads torch). `pyproject.toml` declares `pillow`, `numpy` and `opencv-python-headless`, which were already pinned in `requirements.txt`.

The second read is not in the spec, so the PR proposes it with measurements: on 82 campus signs (12 too blurry for a person to read, 70 readable), the first read alone gave 53 MATCH, and the first read plus the CLAHE copy when not a MATCH gave 59 MATCH, with 0 wrong-room matches and 1.24 reads per photo. The PR also reports that loading the reader and one read peaks at about 2.0 GiB, and two reads at once at about 3.5 GiB, which does not fit the spec's 2 GB server; this needs a team decision before the OCR queue.

When the code was reviewed, it was noticed that:
- `read_text` accepted any Pillow mode, but EasyOCR reads an RGB array as BGR and fails on 1-bit images. Therefore, `read_text` and `local_contrast` now raise `ValueError` for any mode other than `L`.
- The smoke tests' own `reader` fixture built a second EasyOCR reader (about 850 MiB extra). Therefore, the fixture now returns the app's shared reader.
- The first smoke test for the CLAHE copy used a clean sign that the first read already matches, so it passed even if CLAHE did nothing. Therefore, I replaced it with a dim-sign test that the first read does not match, and checked that it fails when `local_contrast` returns its input.

No temporary workaround: nothing calls the module yet, as the route PR will, and the OCR concurrency limit (at most 2 reads, 10 waiting, then 503 `OCR_BUSY`) is left out on purpose and written in the PR. Function lengths: `read_text` 10 lines, `local_contrast` 10, the helpers 3 to 4. Checklist: the allowlist and the CLAHE settings (clip limit 2.0, 8 x 8 tiles) are module constants taken from the measurements; no duplicate code; no dead code. The module is in `app/verification/` and is DFD 3.4 (extract sign text, flow 16 "OCR text, confidence"); the DFD does not change.

**Tests:**
- Happy path: `test_each_box_is_returned_with_its_confidence_in_reading_order`, `test_the_second_pass_copy_spreads_a_dim_area_that_auto_contrast_cannot`.
- Abnormal: `test_a_photo_without_text_gives_no_boxes`, `test_reads_that_arrive_together_build_one_reader`.
- Negative: `test_an_image_that_is_not_grayscale_is_refused_before_reading`, `test_the_second_pass_copy_needs_a_grayscale_image`, `test_importing_the_module_loads_neither_easyocr_nor_torch`.
- 15 unit tests in `tests/backend/test_ocr_reader.py` (a fake `easyocr` module stands in for the real one, so they run in CI), and 3 new integration tests in `tests/backend/test_ocr_smoke.py` with the real models (a sign gives MATCH; a dim sign is matched only on the CLAHE copy; two threads read the same text as one thread). The smoke tests are skipped outside the API image (8 skipped locally); inside the image they passed on three runs.
- On the PR branch the full suite gave 1538 passed, 9 skipped, and `ocr.py` is at 100%. I broke each rule on purpose (no lock, no cache, wrong allowlist, downloads on, GPU on, eager imports, another clip limit, no mode check, and others) and a test failed each time. The PR changes 4 files, +340/-11.

## For PR [#346](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/346): the game side of a photo result

As part of A10 (spec, Stage 2: "validate: status is verifying, attempts_used < 6", "MATCH: location completed, 100 points", "6th attempt without MATCH: location failed, 0 points"; acceptance test cases 1 and 2), the game must check that a photo may be read, and afterwards apply the result.

Therefore, I implemented two functions in the new `app/game/photo.py`:
- `lock_photo_location(student_id, game_id, db)`, before OCR: locks the student, the game, then the current location, and returns 404 `NOT_FOUND` for another student's game, 409 `SESSION_NOT_ACTIVE` for an ended, expired or paused game, 409 `INVALID_STAGE` unless the location is `verifying`, and 409 `ATTEMPTS_EXHAUSTED` when no attempt is left.
- `finish_photo_location(student_id, game_id, session_location_id, matched, db)`, after OCR: every result uses an attempt, a match completes the location (100 points), and the `max_photo_attempts`-th miss fails it (0 points). It scores through `score_finalized_location` and moves on through `move_on`, or completes the game after the last location, and returns `PhotoProgress` (status, attempts, points, engagement result, next location, game state). A result that arrives late is handled: a location replaced by a shuffle gets nothing (A9), a paused game takes the result and stays paused (A8), and a game that ended meanwhile gives 409.

`current_location.py` now has `attempts_left(row)`, shared by `describe` and `photo.py` (+6/-1, no behaviour change). Neither function commits; the route will. The PR lists the decisions for Mia to confirm (both steps lock the student first, to avoid a deadlock with start and reset; `matched: bool` rather than the OCR result; a paused game refuses a new photo).

No issues were found in review of this PR. The PR is a first slice for the client demo: the route will hold the locks while OCR runs, and it will be reworked into the spec's two-step flow when the `photo_attempts` table and Idempotency-Key handling exist. That is why the late-result cases are handled and tested now. Function lengths: `lock_photo_location` 26 lines and `finish_photo_location` 49 lines (both include their docstrings). Checklist: the attempt limit is the setting `max_photo_attempts` (tested by `test_the_attempt_limit_comes_from_the_settings`), the attempts-left formula is shared instead of copied, and there is no dead code. The `INVALID_STAGE` body is built inline here and in `arrival.py` and `navigation.py`; a shared builder is listed in the PR as a follow-up. The file is in `app/game/` because the game owns `attempts_used`; it is DFD 2.6 (finish location) in the game session DFD, with the photo result flow from 3.0. The DFD does not change.

**Tests:**
- Happy path: `test_a_match_completes_the_location_scores_it_and_moves_on` (test case 1), `test_a_match_at_the_last_location_completes_the_game`, `test_a_match_on_the_last_attempt_still_completes_the_location`.
- Abnormal: `test_a_miss_uses_an_attempt_and_stays_in_stage_2`, `test_a_paused_game_takes_the_result_and_stays_paused`, `test_a_location_replaced_by_a_shuffle_gets_nothing`, `test_a_game_that_ended_meanwhile_refuses_the_result`.
- Negative: `test_the_last_attempt_without_a_match_fails_the_location_and_moves_on` (test case 2), `test_lock_refuses_a_new_photo_and_writes_nothing`, `test_another_students_game_is_never_touched`, `test_a_second_result_for_a_finished_location_gets_nothing`.
- They are integration tests with a real PostgreSQL database, in `tests/backend/test_photo_game.py` (22 tests on the branch; 20 when the PR was opened, 2 boundary tests were added later). `test_current_location.py` still passes unchanged.
- On the PR branch the full suite gave 1489 passed, 6 skipped, with `photo.py` and `current_location.py` at 100%. I broke each rule on purpose (16 changes, such as no student lock, a paused game allowed, a shuffled row accepted, no scoring) and a test failed each time. The PR changes 3 files, +494/-1.

## Regression run, diagrams

- I merged the seven A10 branches (the three from week 10 and the four from this week) into one temporary branch and ran the full suite: **1744 passed, 9 skipped, 0 failed**. The 9 skips are the 8 OCR smoke tests (they only run in the API image) and 1 other. `ruff check`, `ruff format --check` (181 files), `mypy` (81 source files, `--platform linux`) and `dep_graph.py --check` (77 modules, 304 import edges, all rules pass) pass. This run used the Pillow 12.3.0 already installed in my environment; the Pillow 13.0.0 check is the image run in #355 (week 10 log).
- Diagrams: I compared the photo verification DFD (`dfd_level1_photo_verification`: 3.2 Validate upload, 3.3 Re-encode photo, 3.4 Extract sign text, flows 9, 11, 16, 17 and 23) and process 2.6 Finish location in the game session DFD with these PRs. The processes and flows all exist, so no diagram changes. The second CLAHE read is not drawn as its own step; it is another pass through 3.4, so the diagram stays as it is. The flows to D6 Photo Attempts are not built yet; they come with the `photo_attempts` table PR.
