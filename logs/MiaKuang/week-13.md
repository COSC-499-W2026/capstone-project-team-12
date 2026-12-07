# Week 13 Individual Log

## Mia Kuang

Week 13 (Nov 30 – Dec 6)

**This week** I merged nine PRs. Five were the PRs left open last week: Basic games in one building (#433, #434), `require_player` on the game routes (#450) and two #348 follow-ups. The other four were new: `PATCH /me/profile` through one accounts service (#472), the security tests for #18, the admin photo rate limit (#515) and clue plays on a deactivated location (#500). Eddy approved all nine, Fabiha eight and Kaedyn six. Two PRs are still open: the CI rule checks (#526) and the README diagrams (#37).

| PR | What | Files | Lines | Tests | Status |
|---|---|---|---|---|---|
| #474 | Each eligible location's building (#433) | 3 | +156 / -108 | 1 | Merged Dec 3 |
| #475 | A Basic game draws from one building (#434) | 8 | +289 / -39 | 7 | Merged Dec 3 |
| #477 | Database check that ended games have an end time (#348) | 10 | +77 / -14 | 1 | Merged Dec 3 |
| #509 | End time in the account export (#348) | 3 | +37 / -1 | 1 | Merged Dec 4 |
| #480 | `require_player` on the game routes (#450) | 6 | +94 / -44 | 3 | Merged Dec 4 |
| #538 | `PATCH /me/profile` calls one accounts service (#472) | 4 | +75 / -12 | 1 | Merged Dec 4 |
| #559 | Authorization table, game ownership and answer leak tests (#18) | 3 | +490 / -0 | 5 | Merged Dec 6 |
| #565 | Refuse admin photo uploads before the rate limit counts them (#515) | 2 | +19 / -3 | 1 | Merged Dec 6 |
| #570 | Refuse a clue play on a deactivated location (#500) | 3 | +44 / -10 | 0 | Merged Dec 6 |
| #568 | CI checks for module cycles and service commits (#526) | 6 | +104 / -5 | – | Open, waiting for review |
| #572 | Updated architecture diagram and DFDs in the README (#37) | 9 | +57 / -15 | – | Open, waiting for review |

Tests are new test functions (a parametrized test counts once, a rewritten test doesn't). Generated files are not included.

**How I checked code quality on every PR.** I ran ruff, strict mypy, the component dependency check, the alembic checks and the full test suite. I also removed each line under test to see its test fail. The sections below only list what these checks or the reviews found.

**One thing went wrong: a security test in #559 could never fail.**

- The answer leak test scanned the app's logs for passwords, tokens and answers. It only read the `app.*` loggers, and none of them log in that flow. Eddy caught that it always scanned empty text. Therefore, it now scans every logger except SQLAlchemy's and fails if nothing was captured. A second test logs a password on purpose and checks that the scan finds it.
- After that fix, #559 grew to 519 lines, over the limit. I had also added a no-token check for 62 routes, which `test_role_access.py` already covers. Therefore, I removed it, and the PR ended at 490 lines.
- **Lesson: a test that checks something is absent must also show it can find it.**

**A second thing went wrong: #480 broke on rebase.** Eddy's #494 renamed the shared photo test fixtures on main. My new photo test still used the old names, so it failed after the rebase. Therefore, I switched it to the new fixtures.

## PR #474: Each eligible location's building (#433)

**Requirement:** As part of #433, a Basic game keeps the student in one building, as the client asked on Nov 19. The draw needs each location's building for that. Therefore, I implemented a content lookup that gives each eligible location's building.

**Data modeling:** A building is the code of the room number (`COM` for `COM 316`). The `room_number_format` constraint already allows only one spelling, so no new column is needed.

**Generated code review:** I found nothing to fix in the generated code.

**Code quality:** No temporary workaround. Functions are 3 to 33 lines. The longest, `location_snapshot`, moved unchanged.

**Teammate review:** Eddy asked for direct tests of the new lookup, since it was only tested through another function. Therefore, the ineligible, missing-phrase and no-write tests now call it too. Kaedyn suggested calling it a "building code". I kept "building", since the module comment defines it.

**Design:** Written in a new `app/content/eligibility.py`, and `content/interface.py` only re-exports it, as #464 asks. Content owns locations, so the building rule lives there. It serves 2.1 Start session, which reads eligible locations.

**Tests:** 1 integration test in `tests/backend/test_content_eligibility.py`. Happy path: two rooms in one building share its code, and a third is in another. Abnormal: an ineligible location and a language without feedback phrases are left out. Negative: the lookup never writes or loads a location. The full suite passed before merge.

## PR #475: A Basic game draws from one building (#434)

**Requirement:** As part of #434, a student starting a Basic game plays every location in one building. Therefore, I implemented the one-building draw for start, reset and shuffle of Basic games. Advancing and Challenging games don't change.

**Generated code review:** When I reviewed the draw, I noticed the per-building count was written twice, for carry-over and shuffle. Therefore, it is one helper. Two 409 tests also differed only in data, so they became one parametrized test.

**Code quality:** No temporary workaround. Functions are 5 to 40 lines. The longest, `draw_locations`, already existed; it now chooses the building before picking locations.

**Teammate review:** Fabiha pointed out that a shuffle lost the building once the game's locations stopped being eligible. Therefore, the shuffle reads the building of the game's own locations, eligible or not. Eddy found that `test_draw_locations.py` was 503 lines. Therefore, the building tests moved to their own file. He also suggested saving the building on the game. I didn't: room numbers are unique and a game lasts at most a day, so it isn't worth a migration.

**Design:** Written in `app/game/draw.py`, because game owns the draw and may import content. It serves 2.1 Start session and 2.5 Control session (reset and shuffle).

**Tests:** 7 integration tests in `tests/backend/test_draw_buildings.py` and `tests/backend/test_content_eligibility.py`. Happy path: the building with the most uncompleted locations is chosen, and an Advancing game can still mix buildings. Abnormal: a carry-over keeps its building, and is dropped when that building is too small now. Negative: no building with enough locations gives 409 `NOT_ENOUGH_CONTENT`, and so does a shuffle with nothing left in the building. The full suite passed before merge.

## PR #477: Database check that ended games have an end time (#348 part 3)

**Requirement:** As part of #348, every finished game has an end time, which the history relies on. Nothing in the database enforced it. Therefore, I added a database check, and the daily reset limit and the carry-over now read the end time too.

**Data modeling:** A new check constraint says a game has `ended_at` exactly when it is completed or abandoned. The migration first fills `ended_at` for any finished game still without one. It is a new migration, so a database already upgraded by #471 still gets it.

**Generated code review:** When I reviewed the plan, I noticed it put the check into #471's migration. A database already at #471 would never run it. Therefore, it is a new migration. The plan also missed one of the six tests that end a game by hand.

**Code quality:** No temporary workaround. Functions are 4 to 36 lines. The longest, `_carried_over`, already existed. `test_engagement_interface.py` (812 lines) is over 500; this PR changed one line in it. Splitting it is a follow-up.

**Teammate review:** Eddy pointed out that the check would reject games ended by code from before #471, if both ran in one deploy. Therefore, the PR has a release plan, and the backfill runs before the check is added. The plan was to merge it over the winter break. It merged on Dec 3 instead, because the team wanted to finish as many refactors as possible before the break. We have no production deploy yet, so no running code is older than #471.

**Design:** The check is in `app/models/game.py` and its migration. The reset limit (`app/game/control.py`) and the carry-over (`app/game/draw.py`) read the same column. It serves 2.5 Control session and 2.7 Report status & history.

**Tests:** 1 integration test in `tests/backend/test_game_schema.py`. Negative: the database refuses a completed game without `ended_at` and an open game with one. Happy path and abnormal: the reset and carry-over tests pass unchanged, since their results are the same. The full suite passed before merge.

## PR #509: End time in the account export (#348 part 4)

**Requirement:** As part of #348, an admin exports a user's data. Expired and class-closed games showed only their last action. Therefore, the export includes when each game really ended.

**Code quality:** No temporary workaround. The changed function, `_game`, is 18 lines.

**Teammate review:** Eddy pointed out that the test only exported an open game, so `ended_at` was always null. Therefore, a new test exports an expired game whose end time differs from its other times. Kaedyn suggested a description for the new field. I left it out, since no other time field in the export has one.

**Design:** Written in `app/game/export.py`, since game owns its rows; accounts only assembles the export. It serves 1.8 Export user data.

**Tests:** 1 integration test in `tests/backend/test_admin_user_export_api.py`. Happy path: the existing export test checks `ended_at`. Abnormal: an expired game exports its real end time, not its last action. The full suite passed before merge.

## PR #480: `require_player` on the game routes (#450)

**Requirement:** As part of #450, admins don't play games. Each game route checked the role by hand. Therefore, every player route, start included, uses the `require_player` dependency. An admin still gets 403, now also for an invalid body.

**Generated code review:** When I reviewed the routes, I noticed `UserRole` was still imported in `games.py` but no longer used. Therefore, I removed it.

**Code quality:** No temporary workaround. Functions are 14 to 60 lines. The longest, `upload_photo`, already existed; most of it is its API description.

**Teammate review:** Eddy pointed out that the admin photo test would pass even without the role check. Therefore, it makes the game's own student an admin and checks that no attempt was used. He also asked for a test that stops new game routes from skipping the check. Therefore, a test scans every game route. Refused admin uploads counting toward the rate limit became #515.

**Design:** Written in the routes (`app/api/v1/games.py`, `verification.py`, `clue_plays.py`). Who may call a route is an entry-layer check, so `play()` no longer needs the user. It guards processes 2.1 to 2.7 and 2.9.

**Tests:** 3 integration tests in `tests/backend/test_photo_api.py` and `tests/backend/test_role_access.py`. Happy path: every game, photo and clue play route depends on `require_player`. Abnormal: the game's own student, made an admin, gets 403 with no OCR read. Negative: an admin with an empty body or a bad game ID gets 403, not 422. The full suite passed before merge.

## PR #538: `PATCH /me/profile` calls one accounts service (#472)

**Requirement:** As part of #472 and #464, a student changes their class and Practice language in one request. The route ran both steps itself. Therefore, it calls one accounts service and commits once. Nothing changes for users.

**Generated code review:** When I reviewed the route, I noticed the service was imported under another name to avoid a clash. Therefore, I renamed the service to `change_profile`. The "not sent" marker was also private, so callers couldn't type it. Therefore, it is an exported enum.

**Code quality:** No temporary workaround. Functions are 5 to 21 lines. `api/v1/me.py` is 569 lines, the same as main. Splitting it is #530.

**Teammate review:** Kaedyn pointed out that the service test repeated the API tests. Therefore, it now sends both changes in one call and checks that nothing is committed. Eddy found that the description didn't match the branch. Therefore, I updated it. He also asked for two more service tests. I didn't add them, because the API tests already catch those cases.

**Design:** Written in `app/accounts/profile.py`, since accounts owns the profile and the order of its changes. It serves 1.4 Manage profile.

**Tests:** 1 unit test in `tests/backend/test_current_class.py`. Happy path: one call with a class and a language applies both. Negative: the service never commits or rolls back. Sending `null` and leaving the class out stay in `test_profile_api.py`. The full suite passed before merge.

## Test PR #559, written to assess the functionality in #18 (security)

**Requirement:** As part of #18, the spec asks that students, TAs, owners and content managers only do what the Authorization table allows. No response or log may leak an answer. Therefore, I wrote tests for all 72 API routes and a full class game. No app code changed.

**Generated code review:** When I ran the tests, I noticed several generated mistakes. The guard scan crashed on a dependency without a name. The leak test read a field from the wrong response and left out required query parameters. Therefore, I fixed each one. The first hand-off also said 74 routes; it is 72.

**Code quality:** No temporary workaround. The PR is 490 lines (see above).

**Teammate review:** Eddy found that the log check could never fail (see above). He also asked to scan error bodies, rounded coordinates and the email in other views, and to try class staff as intruders. Therefore, all four are in. Fabiha asked that four table rows change when #569 lands. That is a follow-up.

**Design:** Three test files, one per rule: `test_authorization_table.py`, `test_game_ownership.py` and `test_answer_leaks.py`. They check the spec's Authorization table across every process.

**Tests:** 5 integration tests. Happy path: every route has the guard of its table row. Abnormal: a refused request (wrong stage, too far, too soon) leaks nothing in its error body. Negative: another student, the class owner and a TA get 404 on all 12 game routes, and the game doesn't change. The full suite passed before merge.

## PR #565: Refuse admin photo uploads before the rate limit counts them (#515)

**Requirement:** As part of #515, an admin's photo upload is refused with 403. Refused admin uploads still counted toward the photo limit, so the 11th got 429 instead. Therefore, the photo limit now checks the role first. Students and staff don't change.

**Generated code review:** I found nothing to fix in the generated code.

**Code quality:** No temporary workaround. The changed function, `photo_rate_limit`, is 3 lines.

**Teammate review:** Eddy found nothing blocking. He checked that the role check still runs once per request.

**Design:** Written in `app/api/rate_limit.py`, the entry layer, where the limit already runs as a dependency. It guards 2.6 Count photo, finish location.

**Tests:** 1 integration test in `tests/backend/test_rate_limit.py`. Negative: with the limit set to 1, an admin uploads twice and gets 403 both times, never 429. Happy path: the existing student limit test passes unchanged. The full suite passed before merge.

## PR #570: Refuse a clue play on a deactivated location (#500)

**Requirement:** As part of #500, a student plays the clue of the current location. If staff deactivated that location while the student was on the way, the play still counted and showed up in class analytics. Therefore, such a play now gets 409 `STATE_CHANGED`, like pings and confirm-arrival. A play after arrival still counts.

**Generated code review:** When I reviewed the tests, I noticed two new tests repeated existing ones. Therefore, they became cases of the existing parametrized tests.

**Code quality:** No temporary workaround. The changed function, `record_clue_play`, is 28 lines.

**Teammate review:** Fabiha and Eddy found nothing blocking.

**Design:** Written in `app/game/clue_plays.py`, which already refuses late plays. It asks content whether the location is active through the content interface. It is process 2.9 Record clue play, which now reads D4.

**Tests:** No new test functions; two cases were added to existing tests in `tests/backend/test_clue_plays.py`. Negative: a play on a deactivated location while navigating gets 409 and writes nothing. Happy path: a play on a deactivated location after arrival still counts. The full suite passed before merge.

## Other work this week

- **Spec and issues:** On Dec 6, I updated the system architecture, DFD Level 0, Level 1 and all five Level 2 diagrams. They match main with #541, #563, #567, #569 and #570 merged. The frontend is marked planned. Photos now go to the game, which calls verification. The diagrams gained daily challenges, statistics, clue plays and bulk imports. Account deletion removes a student's photos, and a daily job purges old photos (3.6 Purge old photos). A clue play now checks that its location is still active. I connected 13 arrows that weren't attached to anything. #572 puts the diagrams in the README as SVGs, with names that match the code. In the spec, I updated the difficulty levels to match main. I wrote the load test report for #18 and shared it on the team Drive. I opened 16 follow-up issues (#521–#536) for interface imports and file splits, mostly for the winter break. I also opened #539, #558 and #566.
- **Reviews:** I reviewed 23 of my teammates' PRs this week: 10 from Eddy, 12 from Fabiha and 1 from Kaedyn. Rounds only count my reviews from Nov 30 to Dec 6.

| PR | Author | What | Rounds this week | Outcome |
|---|---|---|---|---|
| #493–#496 | Eddy | OCR queue and two-phase photo cleanup (A10) | 1 to 2 change requests each, then approved | Merged |
| #497 | Eddy | Photo race tests (A10) | 2 change requests, then approved | Merged |
| #499 | Eddy | Difficulty tests (A18) | Approved | Merged |
| #537 | Eddy | Expire unread OCR queue places (A10) | 1 change request, then approved | Merged |
| #541, #563 | Eddy | Delete and purge sign photos (A21) | #541 2 change requests, #563 1, then both approved | Merged |
| #567 | Eddy | Audio reports table (A29) | 1 change request, then approved | Merged |
| #542, #543 | Fabiha | Campus Master count and enrolment status | 1 change request each | Open |
| #544–#547 | Fabiha | Engagement modules out of `interface.py` (#479) | #544, #545 approved; #546, #547 1 change request each | Open |
| #548–#553 | Fabiha | Class and student routes split by feature (#528, #530, #531) | Approved | Open |
| #560 | Kaedyn | Change password in one accounts service (#456) | 1 change request, then approved | Merged |

Most of what I caught was repeated test code: copied fixtures, extra mocks and assertions other tests already make (#493, #497, #537, #541, #567). On #560, a success test couldn't show that the route commits. On #563, a second pass found a 500 error: after the 90-day purge, a retried photo at the same location broke a unique index. On #546 and #547, a 160-line docstring was out of date, so I asked to fold the two PRs and shorten it. On #560, the PR changed two race outcomes under a `refactor:` title, so I asked for `fix:`.
- **Team log:** I wrote the week 13 team log.
- **Presentation (M1, Dec 4):** I prepared the `demo/presentation` branch, which runs the demo page against our backend. It is a separate branch, not merged into main. This week I added 13 commits (18 files, +1036 / -277). The backend now loads demo accounts, content and a class on start. The demo page gained the profile page, the password reset and email-link pages, clue-play counts, Advancing games and shuffle. I also rewrote the demo plan with a quick start. I made the first draft of our slides.
- **Next week:** get the two open PRs merged (#37, #526). Start the winter-break refactors: routes that import only through interfaces and the file splits (#521–#536). Update four rows of the authorization test table once #569 lands.
