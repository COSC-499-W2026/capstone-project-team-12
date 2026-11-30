# Week 12 Individual Log

## Fabiha Afifa

**Week 12 (November 23–29, 2026)**

**This week** I merged 19 PRs into `main`, including all 12 code PRs from the November 21 batch in my previous log. I finished the classroom join and management follow-ups, the remaining A12 achievements and personal statistics, and the clue-play reporting changes. I also moved three route workflows into engagement services. The merge dates below use Pacific time.

**How I checked code quality.** The main risks were concurrent enrolment, partial classroom writes, analytics access and changes to existing API responses. I used PostgreSQL regression tests, route tests and OpenAPI generation where applicable. Mia and Kaedyn reviewed the merged PRs.

| Merged | PRs |
|---|---|
| Nov 23 | [#418], [#419], [#421], [#422], [#423], [#424], [#425], [#426], [#428], [#429], [#430], [#432] |
| Nov 28 | [#447] |
| Nov 29 | [#448], [#501], [#466], [#467], [#502], [#503] |

## PR [#418]: Preserve class selection on join retries (A5, #213)

**Requirement and design.** Retrying the original code should preserve the student's current class selection. I moved selection into the enrolment write and added a class lock shared with archive.

**Tests.** The retry coverage checks that the original enrolment and class selection are preserved.

## PR [#419]: Exercise concurrent joins on PostgreSQL (A5, #213)

**Design and tests.** I used the shared concurrency fixture to exercise the real locking paths. Two concurrent joins for different classes in the same language create one enrolment. Two students competing for a single-use code consume it only once.

## PR [#421]: Archive a class and close its open games (A17, #90)

**Requirement and design.** I added an owner-only archive route that ends active enrolments and open games in one transaction. The service rechecks the roster under the class lock to account for a concurrent join.

**Tests.** The route tests cover archiving, closing open games and enforcing access.

## PR [#422]: Remove and restore students (A17, #90)

**Requirement and design.** I reused the leave-class logic to update enrolment and current-class selection. Removal closes the student's open games in that class, and restoration reactivates the original enrolment.

**Tests.** The route tests cover removal, blocked rejoining by code and restoration.

## PR [#423]: Move student class routes into `me.py` (A5, #213)

**Design and verification.** I moved join and leave into `me.py` while preserving their URLs, tags and operation IDs. The join response uses the enrolment result directly, which removes an extra class-language lookup. I checked the existing API contract during the refactor.

## PR [#424]: Document join retries after code rotation (A5, #213)

**Requirement and design.** I documented when the original code can be retried and when a deactivated code returns `400 INVALID_ACCESS_CODE` or a different valid code returns `409 ALREADY_IN_CLASS_FOR_LANGUAGE`.

**Tests.** The regression test verifies that these requests preserve the original active enrolment and its code.

## PR [#425]: List classroom access codes (A6, #411)

**Requirement and design.** Class owners and assigned TAs can list active, expired and deactivated codes, including for archived classes. Class creation returns the first code's ID.

**Tests.** I tested the list and used the ID returned by class creation to deactivate the initial code.

## PR [#426]: Identify analytics rows by location ID (A16, #414)

**Review and design.** The merged version groups and sorts per-location analytics by location ID. I removed the display label and the location join from the earlier proposal.

**Tests.** Two locations played at the same position still produce separate rows in deterministic order.

## PR [#428]: Unlock Challenge Master (A12, #86)

**Requirement and tests.** The achievements API reports progress per language. The scoring test keeps the badge locked at nine qualifying completions and awards it on the tenth.

## PR [#429]: Unlock Perfect Session (A12, #86)

**Design and tests.** The scoring transaction awards the badge when all five live locations are completed. The tests cover failed and skipped locations and verify that rows replaced by a shuffle are excluded.

## PR [#430]: Unlock Campus Master (A12, #86)

**Design and tests.** I reused the game draw's eligibility rules across difficulties and counted distinct completed locations in the requested language. Repeat visits, failed results and another player's completions cannot fill a gap in coverage.

## PR [#432]: Add personal gameplay statistics (A12, #86)

**Requirement and design.** I added `GET /me/statistics` for completed-location count, completion percentage and average completion time by language and difficulty. The query includes the caller's classroom and Practice results.

**Tests.** The tests cover player isolation, both game contexts and the 30-minute cap per timed completion.

## PR [#447]: Add clue-play totals and averages to analytics (A16, #438)

**Design and tests.** I added average clue plays for finished location results and total clue plays for each student's classroom games. The tests cover zero-play results, students without games and exclusion of Practice and other classes.

## PR [#448]: Expose classroom clue-play rows (A16, #438)

**Requirement and design.** I added the paginated `GET /teacher/classes/{class_id}/clue-plays` route for class owners and assigned TAs. Rows identify the student, game and location and include the clue-play count and result. Date filtering follows the participation export.

**Tests.** The endpoint tests cover access, filtering and rows with zero clue plays.

## PR [#501]: Include skip reasons in clue-play reports (A16)

**Requirement and tests.** I exposed the stored `skip_reason` for skipped results. Other results return `null`. The regression test distinguishes a shuffled-out location with clue plays from a location skipped when the session ended.

## PR [#466]: Guard against room numbers in analytics (A16, #462)

**Teammate review and design.** Mia asked me to keep analytics rows identified by location ID for owners and TAs. I narrowed the change to document the portal lookup through `GET /content/locations` and guard that response.

**Tests and CI.** The TA test checks the full response body for room numbers. The first full CI run reported one PostgreSQL disk-space error on the self-hosted runner.

## PR [#467]: Move leaderboard behavior into engagement (A14, #463)

**Design and review.** The route keeps its existing `require_class_viewer` access dependency. After review, I moved leaderboard availability, archived standings and pagination into `engagement/leaderboard.py`.

**Tests.** The new service test covers a staff viewer when the leaderboard is disabled. Existing route tests cover outsiders and archived standings.

## PR [#502]: Move classroom creation into one service (A6, #469)

**Design.** I moved classroom creation and first-code generation into `engagement/classes.py` and kept the commit at the route boundary.

**Teammate review and tests.** Mia pointed out that the test and route share a session, so reading the row back could pass without a commit. I added commit-count assertions to the successful requests and covered a failure during first-code generation.

## PR [#503]: Move the engagement overview into one service (A13, #473)

**Design and review.** I moved the overview and its result types into `engagement/overview.py` and streak reporting into `streaks.py`. The route validates the response before its single commit and preserves the API schema.

**Tests and CI.** The streak test freezes the clock in the module that reads it. After #467 merged, I kept both sets of imports during conflict resolution and removed a duplicate leaderboard import flagged by Ruff.

## Next week

I plan to check the teacher portal's use of the classroom analytics and clue-play responses and carry the classroom access-code API changes into the technical specification.

[#418]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/418
[#419]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/419
[#421]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/421
[#422]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/422
[#423]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/423
[#424]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/424
[#425]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/425
[#426]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/426
[#428]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/428
[#429]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/429
[#430]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/430
[#432]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/432
[#447]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/447
[#448]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/448
[#501]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/501
[#466]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/466
[#467]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/467
[#502]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/502
[#503]: https://github.com/COSC-499-W2026/capstone-project-team-12/pull/503
