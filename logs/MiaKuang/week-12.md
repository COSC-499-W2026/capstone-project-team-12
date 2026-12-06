# Week 12 Individual Log

## Mia Kuang

Week 12 (Nov 23 – Nov 29)

**This week** I merged nine PRs. Four were the refactors approved last week (#401 to #404). The others were the clue plays (#436) and the last #400 cleanup. Three were follow-ups: the clue-play route through the game interface, ending class games in one service (#457) and the stored end time of a game (#348). Fabiha approved all nine, Kaedyn approved six and Eddy three. I also brought the DFDs in line with the course notation. Five PRs are still open: Basic games in one building (#433, #434), `require_player` on the game routes (#450) and two #348 follow-ups.

| PR | What | Files | Lines | Tests | Status |
|---|---|---|---|---|---|
| #401 | Cap the expire-sessions batches (#315) | 5 | +74 / -10 | 1 | Merged Nov 24 |
| #402 | Shared expire-on-read and badge helpers (#354) | 6 | +41 / -40 | 0 | Merged Nov 24 |
| #403 | Shared page type for paged routes (#354) | 7 | +121 / -80 | 1 | Merged Nov 24 |
| #404 | Game stage and state errors in one place (#400) | 10 | +62 / -128 | 0 | Merged Nov 24 |
| #442 | Count each play of the current clue (#436) | 10 | +365 / -26 | 6 | Merged Nov 25 |
| #446 | One class name check and one staff lookup (#400) | 8 | +70 / -127 | 0 | Merged Nov 25 |
| #465 | Clue plays route through the game interface (#464) | 2 | +8 / -3 | 0 | Merged Nov 29 |
| #470 | End class games in one game service (#457) | 8 | +150 / -101 | 1 | Merged Nov 29 |
| #471 | Store when a game ended (#348) | 13 | +150 / -53 | 1 | Merged Nov 29 |
| #474 | Each eligible location's building (#433) | 3 | +156 / -108 | – | Open, waiting for review |
| #475 | A Basic game draws from one building (#434) | 6 | +259 / -35 | – | Open, waiting for review |
| #477 | Database check that ended games have an end time (#348) | 10 | +77 / -14 | – | Open, waiting for review |
| #480 | `require_player` on the game routes (#450) | 5 | +47 / -39 | – | Open, waiting for review |
| #509 | End time in the account export (#348) | 3 | +9 / -1 | – | Open, waiting for review |

Tests are new test functions (a parametrized test counts once, a rewritten test doesn't). #446 removed three tests that the shared check made redundant. Generated files are not included.

**How I checked code quality on every PR.** I ran ruff, strict mypy, the component dependency check, the alembic checks and the full test suite. I also removed each line under test to see its test fail. The sections below only list what these checks or the reviews found.

**One thing went wrong: the #471 migration had the wrong parent twice.**

- #471 adds a migration. #442 merged first with its own migration on the same parent, so main would have had two alembic heads. Fabiha caught it. Therefore, I pointed #471's migration at #442's.
- Eddy's photo attempts table (#487) then merged on that same parent, and the same thing happened. Eddy caught it this time. Therefore, I rebased again and checked `alembic heads` before asking for review.
- #471 also ended at 13 files, three over the limit. The three files came from Eddy's review and couldn't move to #477 without breaking #471. The PR description says so.
- **Lesson: a migration is only right for the main it was rebased on, so I run `alembic heads` after every rebase.**

## PR #401: Cap the expire-sessions batches (#315)

**Requirement:** As part of #315, the expire-sessions job ends idle games every 5 minutes. A run could loop forever if games kept going idle. Therefore, I capped a run at 20 batches and logged each batch, so a stopped run shows how far it got.

**Code quality:** No temporary workaround. The changed function, `expire_sessions`, is 21 lines.

**Teammate review:** Kaedyn pointed out that the log test counted records from every logger. Therefore, it now counts only the job's own records.

**Design:** Written in `app/cli.py`, the entry layer for scheduled jobs. It calls `expire_idle_sessions` through the game interface. It is process 2.8 Expire idle sessions (DFD Level 2, Run game sessions).

**Tests:** 1 unit test in `tests/backend/test_config.py`, and the job test in `tests/backend/test_expire_sessions.py` was rewritten. Happy path: a normal run expires every idle game. Abnormal: a run that hits the cap leaves the rest for the next run and logs a warning. Negative: a cap of zero is refused at startup. The full suite passed before merge.

## PR #402: Shared expire-on-read and badge helpers (#354 part 1)

**Requirement:** As part of #354, game history and the current-game status each expired idle games their own way. Three queries also filtered badges by language by hand. Therefore, each rule now lives in one function. Nothing changes for users.

**Code quality:** No temporary workaround. Functions are 3 to 84 lines. The longest, `list_unlocked_achievements`, already existed; only its filter changed.

**Teammate review:** Fabiha and Kaedyn found nothing blocking.

**Design:** The expiry is in `app/game/status.py` and the badge filter in `app/engagement/badges.py`, each in the component that owns the rule. They serve processes 2.7 Report status & history and 4.6 Report engagement.

**Tests:** No new tests, since behaviour doesn't change. The existing history, status and badge tests cover both. The full suite passed before merge.

## PR #403: Shared page type for paged routes (#354 part 2)

**Requirement:** As part of #354, game history and the class leaderboard each declared their own page parameters and page fields. Therefore, both use one page type and one set of page parameters. Their responses and OpenAPI names stay the same.

**Code quality:** No temporary workaround. Functions are 2 to 31 lines. `api/v1/classes.py` (759 lines) and `api/v1/me.py` (619 lines) are over 500. They hold every class and student route. Splitting them by feature is a follow-up.

**Teammate review:** Fabiha and Kaedyn found nothing blocking. Kaedyn noted that the clue-play report (#448) could reuse it, which it now does.

**Design:** Written in `app/api/pagination.py`. Page parameters are HTTP details, so they belong to the entry layer, not the shared core. It is not a DFD process. It serves 2.7 Report status & history and 4.7 Serve leaderboard.

**Tests:** 1 integration test, plus one moved from each route's file into `tests/backend/test_pagination.py`. Happy path: the largest page size is accepted. Negative: page 0 and a page size over 100 get 422. The full suite passed before merge.

## PR #404: Game stage and state errors in one place (#400 part 1)

**Requirement:** As part of #400, three game modules built the wrong-stage and deactivated-location errors by hand. Therefore, they are built in one place, with the same codes, messages and details.

**Generated code review:** When I reviewed the plan, I noticed it listed three test files with a copy of the game status fields. There was a fourth. Therefore, all four use the shared set.

**Code quality:** No temporary workaround. Functions are 5 to 44 lines. The longest, `confirm_arrival`, already existed; it runs the position, stage and GPS checks in order.

**Teammate review:** Fabiha noted that one error object now lists its keys in another order. Clients read keys by name, so nothing breaks.

**Design:** Written in `app/game/progress.py`, which already holds the "next location" rule. It serves processes 2.3 Process GPS ping, 2.4 Confirm arrival and 2.5 Control session.

**Tests:** No new tests. Four API test files now share the expected fields from `tests/backend/game_fields.py`. The full suite passed before merge.

## PR #442: Count each play of the current clue (#436)

**Requirement:** As part of #436, teachers want to know which clues students replay most. The student app reports each play of the current clue. Therefore, I implemented `POST /games/{id}/clue-plays` for students, counted per location.

**Data modeling:** A new column, `session_locations.clue_plays`, starts at 0. The request carries the position and the shuffle count the app last saw. A late play from before a move or a shuffle gets 409 `STATE_CHANGED` and isn't counted.

**Generated code review:** When I reviewed the plan, I noticed a play didn't count as a game action. A student replaying the clue before setting off could have the game expire as idle. Therefore, a play counts as activity, like a GPS ping.

**Code quality:** No temporary workaround. Functions are 4 to 74 lines. The longest, `shuffle_game`, already existed, and this PR shortened it by sharing its error.

**Teammate review:** Fabiha pointed out that a shuffle keeps the position, so a late play counted for the new location. Therefore, the request also carries the shuffle count, with a regression test. She also asked for an ID to drop retried plays. I didn't add it: one extra play barely changes the count, and an ID needs a new table and frontend work.

**Design:** Written in `app/game/clue_plays.py`, since the play belongs to the game's current location. It is part of process 2.2 Serve current location, which serves the clue. The DFD flow is added next week.

**Tests:** 6 integration tests in `tests/backend/test_clue_plays.py`. Happy path: each play adds one, and plays are kept per location. Abnormal: a play on an idle game gets 409, the expiry is saved and the play isn't counted. Negative: a late play after a move or a shuffle, and a play on a paused or ended game, are refused without changes. The full suite passed before merge.

## PR #446: One class name check and one staff lookup (#400 part 2)

**Requirement:** As part of #400 (which this PR closes), creating and renaming a class checked the name in two places. Class staff were also looked up in two ways. Therefore, there is one name check and one staff lookup. The leaderboard checks access with the same lookup as the other class routes.

**Generated code review:** When I reviewed the test fix, I noticed it checked the teacher's staff row and needed a comment to explain why. Therefore, it counts the classes before and after, which says what it checks.

**Code quality:** No temporary workaround. Functions are 5 to 45 lines; the longest, `create_class`, already existed. `api/v1/classes.py` is 755 lines (see #403).

**Teammate review:** Fabiha pointed out that the shared check changed the error message for a renamed class. Therefore, each caller keeps its own message, checked exactly. Kaedyn found that the API conventions still used the removed function as an example. Therefore, I replaced it.

**Design:** The name check is in `app/engagement/classes.py` and the staff lookup in `app/accounts/interface.py`. Engagement can't import accounts, so staff checks stay in accounts and run on the routes. They serve 4.1 Set up classes and 4.7 Serve leaderboard.

**Tests:** No new tests. The leaderboard test now covers a TA with a student account who isn't enrolled. Three tests of the removed copies were dropped. The full suite passed before merge.

## PR #465: Clue plays route through the game interface (#464)

**Requirement:** The spec says code outside a component imports it only through its interface. The clue-play route now does. No behaviour change.

**Teammate review:** Eddy pointed out that the scheduled jobs now load about twice as many modules. I measured it: about 15 ms more per run, so I kept the plain import. He also found the interface's docstring only mentioned other components. Therefore, it now includes routes and scheduled jobs.

## PR #470: End class games in one game service (#457)

**Requirement:** As part of #457, archiving a class, removing a student or a student leaving ends their open games in the same change. The routes ran both steps themselves and rolled back by hand. Therefore, each is one game service, and each route calls it and commits once.

**Generated code review:** When I reviewed the new test, I noticed the archive case failed even though the route never commits. Locking the class commits a savepoint, and the commit fixture counted it. Therefore, the test watches the session's real commit.

**Code quality:** No temporary workaround. Functions are 4 to 45 lines. The longest, `archive_class`, already existed; it locks the students and the class. `api/v1/classes.py` (861), `engagement/interface.py` (909) and `api/v1/me.py` (572) are over 500 lines. Splitting them is a follow-up.

**Teammate review:** Eddy found that the description pointed to the wrong follow-up issue. An example in the API conventions also used a function the interface no longer exports. Therefore, I fixed both, and the old engagement functions say which game service routes call. Fabiha asked that the failure test also read the saved state from a fresh session. Therefore, it now opens a new session and checks that the enrolment, the student, the class and the game are unchanged.

**Design:** Written in `app/game/sessions.py` and exported from the game interface. Game may import engagement but not the other way, so the flow lives in game. It serves 4.3 Archive class, remove or restore student and 4.4 Join or leave class, which end games in 2.0.

**Tests:** 1 integration test, parametrized over archive, remove and leave, in `tests/backend/test_game_interface.py`. Negative: when ending the games fails, the route commits nothing. Happy path and abnormal cases stay in the existing archive, remove and leave tests. The full suite passed before merge.

## PR #471: Store when a game ended (#348 part 2)

**Requirement:** As part of #348, a student's history and game summary show when each game ended. An expired or class-closed game showed the student's last action instead. Therefore, the end time is stored and both pages read it.

**Data modeling:** `game_sessions.ended_at` is a new nullable column. The migration fills it for games that already ended, with the same rule as new games. The database check that every ended game has it is in #477.

**Generated code review:** When I reviewed the expiry, I noticed a game ended at the time the expiry ran. Reading a game also expires it, so a game left on Monday and opened on Saturday showed Saturday. Therefore, it ends at its last action plus the idle limit.

**Code quality:** No temporary workaround. Functions are 15 to 50 lines. The longest, `abandon_sessions`, is one update for every way a game is abandoned. `api/v1/me.py` is 569 lines (see #470). The PR is over the size limit; see above.

**Teammate review:** Fabiha found the migration parent problem (see above). Eddy pointed out that a game already idle when its class closed ended at the close. Therefore, it ends at whichever came first. He also asked that old expired games follow the new rule. Therefore, the migration fills them the same way.

**Design:** Written in `app/game/sessions.py`, where every way a game is abandoned already goes. The history and the summary only read it. It serves 2.7 Report status & history and 2.8 Expire idle sessions.

**Tests:** 1 integration test in `tests/backend/test_game_interface.py`, parametrized over three cases. Happy path: a game only found idle now ends at its idle limit. Abnormal: a game last played five days ago and then closed with its class ends at its idle limit. Negative: in every case, the student's last action is not overwritten. The full suite passed before merge.

## Other work this week

- **Spec and issues:** I updated the DFDs on Nov 23–25. The Level 1 processes are now circles named verb + noun, two-way arrows became one-way flows, and Level 1 now matches the Level 2 diagrams. Stores and the email provider have the same names on every diagram and in the system architecture. The details are in the week 12 team log. In the spec, I updated the Architecture rule: a flow across two components runs in the component that may import the other. I opened #500 (a clue play on a deactivated location) and seven more issues. #462: TAs must not see room numbers in class analytics. #463, #469, #472 and #473 are follow-ups that make the leaderboard, class, profile and engagement routes call one service each. #464 (routes import components only through their interface) and #479 (engagement's flows move out of `interface.py`) are refactors for the winter break.
- **Reviews:** I reviewed 33 of my teammates' PRs this week: 17 from Kaedyn, 9 from Eddy and 7 from Fabiha. 31 merged, and Eddy's two difficulty PRs (#498, #499) are still open. Rounds only count my reviews from Nov 23 to Nov 29. For #439, #440, #445, #447, #448 and #410, earlier rounds were in week 11.

| PR | Author | What | Rounds this week | Outcome |
|---|---|---|---|---|
| #410 | Kaedyn | Audit log service (A27) | 2 change requests, then approved | Merged |
| #439 | Kaedyn | Admin router and `POST /admin/staff` (A27) | 2 change requests (4 in total with week 11), then approved | Merged |
| #440 | Kaedyn | `GET /admin/staff` (A27) | 1 change request after my week 11 approval, then approved | Merged |
| #445 | Kaedyn | Deactivate and reactivate staff (A27) | 1 comment, then approved | Merged |
| #504–#507 | Kaedyn | Set password, edit user, class transfer, user list and reset link (A27) | 1 to 2 change requests each, then approved | Merged |
| #458–#461 | Kaedyn | Account export and anonymization (A21) | 2 to 3 change requests each, then approved | Merged |
| #481, #482, #484, #485 | Kaedyn | TA invitations (A26) | 1 to 2 change requests each, then approved | Merged |
| #415 | Kaedyn | Class names and languages in `GET /me/profile` | 1 change request and 2 comments, then approved | Merged |
| #487, #488, #490 | Eddy | Photo attempts table and OCR results (A10) | 1 change request each, then approved | Merged |
| #491 | Eddy | Begin a photo upload in game (A10) | 3 change requests, then approved | Merged |
| #492 | Eddy | Two-phase photo route (A10) | 2 change requests, then approved | Merged |
| #510 | Eddy | Count a photo's result in game (A10) | Approved | Merged |
| #296 | Eddy | Limit the size of request bodies | Approved | Merged |
| #498, #499 | Eddy | Difficulty levels in the API and tests (A18) | #498 approved, #499 1 change request | Open |
| #447, #448 | Fabiha | Clue plays in class analytics and the raw report (A16) | #447 1 comment, then approved; #448 2 change requests, then approved | Merged |
| #466 | Fabiha | Room numbers in class analytics (A16) | 1 change request, then approved | Merged |
| #501 | Fabiha | Skip reasons in the clue-play report (A16) | Approved | Merged |
| #467, #502, #503 | Fabiha | Leaderboard, class creation and engagement overview in one service each | 1 to 2 change requests each, then approved | Merged |

Most of what I caught was about where code lives. Routes imported component internals instead of the interface (#439, #440, #445, #458, #460), and new services were written in `engagement/interface.py` instead of their own module (#459, #467, #502, #503). #491 split the photo flow into building blocks for the route to wire together, which #464 asks us not to do. Therefore, game now owns the whole flow. Several routes kept transaction logic, such as a commit in `except` to keep an audit entry (#458, #460) or `try/except` with `db.rollback()` (#484, #485). Success tests also couldn't show that a route commits, because the test and the route share one session (#492, #502, #504–#507). Therefore, they now check the commits with `transaction_calls`. I also found deleted accounts that could still be edited, transferred to or sent a reset link (#505–#507), and an export that left out data we store, like the location row id an award points to (#459). The rest was repeated code and tests: an unused `list_events` (#410), copied sign-up checks (#439), copied fixtures (#461, #482, #488, #490) and tests that repeat other checks (#415, #487, #499). On #466, I changed direction after checking main: analytics rows stay identified by location ID only, even for owners.
- **Next week:** get the Basic one-building PRs merged (#433, #434), which also needs demo content with five Basic locations in one building (#435). Finish #348: the database check, the export and the streak in the summary. Get #450 merged and start #472 and #500. Add the clue plays and the end time to the DFDs and the ER diagram.
