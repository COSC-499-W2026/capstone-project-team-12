# Week 10 Individual Logs
## Eddy Tian

(Nov. 9th - Nov. 15th)

Tasks Completed:
This week I built the first back-end pieces of photo verification (requirement A10) that do not need a route or a database table: the shared upload reader and the sign-text matching. I also bumped Pillow before any photo code uses it. Nothing is wired to `POST /games/{id}/verification/photo` yet. Three PRs, all merged into `main` on Nov. 15th:
- **Shared upload reader**, in #337: `read_upload` moves from `content` to `app/services`, so photo uploads can use it.
- **Sign matching**, in #338: read a room number out of OCR text and apply the spec's decision table.
- **Pillow security bump**, in #355: Pillow 12.3.0 to 13.0.0.

These PRs are for A10 ("The system shall receive an image and extract text from it to verify the room sign": text normalised to three letters and three or four digits, and a match needs the building letters and OCR confidence of at least 0.60). Test case 2 (a photo of a different room returns NO_MATCH) depends on the decision table in #338.

## For PR [#337](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/337): share `read_upload`

As part of A10, a student uploads a sign photo, and the server must refuse a file over the size limit with 413 `FILE_TOO_LARGE` the same way the audio upload does. `verification` may not import a `content` module, and the spec puts services used by several components in `app/services`.

Therefore, I moved `read_upload` and `BYTES_PER_KB`/`BYTES_PER_MB` from `app/content/uploads.py` to `app/services/uploads.py` (a `git mv`; only the module docstring changes), and updated the two callers (`content/audio_files.py`, `content/location_import.py`), so that the photo code can reuse the check without duplicating it. No behaviour changes.

When the code was reviewed, it was noticed that the new `test_read_upload.py` had `test_units_are_binary`, which copied the module's own definitions (`== 1024`) and so tested no behaviour. Therefore, I removed it; the binary units are still checked by behaviour, because the audio size tests build their limits from their own `ONE_MB = 1024 * 1024`.

No temporary workaround. `read_upload` is 8 lines. Checklist: no hardcoded values (the limit is passed in by the caller), no duplicate code (this PR removes the need to copy it), no dead code. The helper lives in `app/services/uploads.py` because services shared by several components go there. It is used by DFD processes 3.2 (photo upload) and 5.3 (audio upload); the DFD does not change.

**Tests:**
- Happy path: `test_file_up_to_the_limit_is_returned_whole`.
- Abnormal/negative: `test_file_one_byte_over_the_limit_is_refused_with_the_callers_message` and `test_large_file_is_read_no_further_than_one_byte_past_the_limit`.
- 5 unit tests in `tests/backend/test_read_upload.py`; the existing audio and CSV size tests (`test_audio_files.py`, `test_location_import.py`, `test_content_uploads_api.py`) pass unchanged, which covers the integration side.
- On the PR branch the full suite gave 1475 passed, 6 skipped, and `app/services/uploads.py` is at 100%. `dep_graph.py --graph --check` gives the same 71 modules and 277 edges. The PR changes 4 files, +38/-3.

## For PR [#338](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/338): sign matching and the decision table

As part of A10 (spec, Stage 2: "Normalise candidates ... keep tokens matching `[A-Z]{3}\d{3,4}` ... adjacent boxes are joined", plus the decision table), the server must turn the text boxes OCR read from a photo into MATCH, UNCLEAR or NO_MATCH against the location's accepted answers.

Therefore, I implemented `decide(boxes, accepted_answers, thresholds) -> Decision` in the new `app/verification/matching.py`. Each OCR box is split into words; a candidate is one word or two neighbouring words joined (with the lower confidence); it must fit the accepted-answer format (`ANSWER_PATTERN`, reused from `models/content.py`), and one letter after the number is left out (`LIB 314W` gives `LIB314`). When OCR lists the number's box before the letters' box, the two are also joined the other way round. The best candidate decides. I also added `PhotoResult` (match / unclear / no_match) to `models/enums.py`, and the settings `OCR_MATCH_CONFIDENCE` (0.60) and `OCR_UNCLEAR_CONFIDENCE` (0.45) to `app/config.py`, which must be between 0 and 1, with unclear not above match. `MatchThresholds.from_settings()` reads them once.

I replayed the OCR text of 82 photos of campus signs (81 with a room label; the photos are not in the repo) through `decide`: the first version gave 45 MATCH, and the final one 56 MATCH, 10 UNCLEAR, 15 NO_MATCH, with 0 wrong-room matches when each photo is checked against the other 57 rooms. The PR lists the choices the spec leaves open (what "one character away" means, letters before the number, the reversed order) for the team to confirm.

When the code was reviewed, it was noticed that:
- `ROOM 333` was read as the building `OOM` and `SCII 333` as `CII`, both NO_MATCH. Therefore, I split each box into words and only accept a whole word or two neighbouring words.
- Unsure letters hid a clear number: `SCI` (0.3) + `333` (0.95) gave NO_MATCH, while `333` alone gave UNCLEAR. Therefore, letters below 0.45 now count as unreadable.
- The room-number format was written twice. Therefore, I reused `ANSWER_PATTERN`.
- A longer number like `91234` could have been read as the answer `1234`, with no test. Therefore, I added `test_a_longer_number_does_not_hold_a_four_digit_answer`.
- A branch of the one-character-away check could never run. Therefore, I rewrote it without that branch.

No temporary workaround: `decide` is the real decision table, and it follows the agreed interface that the route will call. Function lengths: `decide` 47 lines, the helpers 2 to 12 lines each. Checklist: the two thresholds are settings, not constants; the format is reused; there is no dead code (the unreachable branch was removed). Text of a candidate is kept out of `repr`, so a log line or traceback never shows a room number (rule 1, never send OCR text to the student). The file is in `app/verification/` because it is part of component 3 (verification); it is DFD 3.4 (normalise text) and 3.5 (apply decision table). The DFD does not change.

**Tests:**
- Happy path: `test_decision_table_for_a_room_number`, `test_four_digit_room_number_matches`, `test_building_letters_and_number_in_neighbouring_boxes_are_joined`.
- Abnormal: `test_number_without_its_building_letters_is_unclear`, `test_building_letters_read_too_unsure_count_as_unreadable`, `test_one_digit_missing_from_a_four_digit_room_is_unclear`.
- Negative: `test_nothing_readable_is_no_match_without_a_candidate`, `test_a_longer_number_does_not_hold_a_four_digit_answer`, `test_repr_never_shows_the_ocr_text`, and 3 settings tests in `test_config.py` (defaults, range, unclear not above match).
- They are unit tests (fixed OCR outputs, no database), in `tests/backend/test_sign_matching.py` (71 tests when merged; 67 when the PR was opened) and `tests/backend/test_config.py`.
- On the PR branch the full suite gave 1542 passed, 6 skipped, and `matching.py` is at 100%. I also broke each rule in turn and a test failed every time except one (counting identical strings as "one away", which cannot change a result). The PR changes 5 files, +485/-2 (+472/-2 when the PR was opened, before the later review fixes).

## For PR [#355](https://github.com/COSC-499-W2026/capstone-project-team-12/pull/355): bump Pillow to 13.0.0

As part of A10, every student photo will go through Pillow, but `requirements.txt` pinned Pillow 12.3.0, for which Dependabot flags 43 advisories (5 critical, 24 high, 14 moderate), all fixed in 13.0.0. None can be used on `main` today, because nothing under `app/` opens an image yet; after the photo route, for example, a crafted JPEG could trigger a heap overflow (GHSA-8g5g-8vmr-9782), and a 126-byte animated PNG makes Pillow allocate about 1.9 GB, which would stall the only Uvicorn worker.

Therefore, I changed one line of `src/backend/requirements.txt` (12.3.0 to 13.0.0), with no code change. The photo-checks PR (#341) requires `pillow>=13.0` in `pyproject.toml`, so installing from the ranges cannot fall back to 12.x. This must merge before #341, because CI and the image install from `requirements.txt`. No issues were found in review, there is no workaround and no code to check for the list of problems. The DFD does not change.

**Tests:** no new test, because the PR changes no code. The check is the existing suite and the OCR smoke tests in the image: on the PR branch the full suite gave 1469 passed, 6 skipped, and inside the API image the OCR smoke tests passed on Pillow 13.0.0. The PR changes 1 file, +1/-1.

## Regression run, diagrams

- Each PR's full suite passed on its own branch (1475, 1542 and 1469 passed, 6 skipped each; see the PR sections). The Pillow 13.0.0 check is the image run in #355. The combined run of all the A10 branches is in the week 11 log.
- Diagrams: I compared the photo verification DFD (`dfd_level1_photo_verification`: 3.2 Validate upload, 3.4 Extract sign text, 3.5 Apply decision table) and the audio upload (5.3) with #337 and #338. The processes and flows these PRs use all exist, so no diagram changes. #355 changes no code, so it has no diagram.
