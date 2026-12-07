# Week 13 Team Log (Nov. 30 - Dec. 6)

Authors: Mia Kuang

## Goal

This week, we decided to focus on merging the PRs left open in week 12, with the goal of a complete, tested backend for the M1 submission on Dec 6. That meant Basic games in one building (#433, #434), the #348 follow-ups, `require_player` on game routes (#450), the A10 OCR queue and the A18 difficulty tests. We also planned to delete sign photos for privacy (A21, #94), test security (#18) and update the diagrams (#37). Finally, we prepared and gave the M1 presentation with a live demo (#36).

## Work distribution

Only PRs merged into `origin/main` between Nov 30 and Dec 6 count as merged. Sizes are each PR's diff. Details are in each person's individual log.

- **Mia** focused on the open game PRs from week 12, the security tests (#18), the CI rule checks (#526), the diagrams in the README (#37) and the presentation demo (#36). Mia also made the first version of the slides.
  - *Merged:* 10 PRs, 55 files, +1,522/-257: #474, #475, #477, #509, #480, #538, #559, #570, #568 and #572. See `logs/MiaKuang/week-13.md`.
  - *Not merged yet:* the admin photo rate limit (#565, issue #515). The presentation demo page on `demo/presentation` (13 commits this week) stays off main by design. It added demo seed data, a profile page, the reset-password and email-link pages, clue play counts, and Advancing games with shuffle. Its demo plan was rewritten.
- **Eddy** focused on the OCR queue (A10), the difficulty tests (A18), deleting sign photos (A21, #94) and the audio reports table (A29).
  - *Merged:* 11 PRs, 56 files, +3,105/-706: #493, #494, #495, #496, #497, #537, #498, #499, #541, #563 and #567. See `logs/EddyTian/week-13.md`.
  - *Not merged yet:* none.
- **Fabiha** focused on Campus Master counts, enrolment status, and splitting engagement and class route files (#479, #528, #530, #531).
  - *Merged:* none.
  - *Not merged yet:* 12 PRs, 40 files, +2,136/-1,921: #542 to #553. Eight of them are stacked. See `logs/FabihaAfifa/week-13.md`.
- **Kaedyn** focused on the change-password service (#456), the login test split (#534) and the admin checks found by the #18 tests (#558).
  - *Merged:* 3 PRs, 16 files, +506/-402: #560, #561 and #569. See `logs/KaedynHindley/week-13.md`.
  - *Not merged yet:* none.

We considered two other workload distributions (AI-suggested). First, Mia could have fixed the admin routes she found in #18 herself. We gave them to Kaedyn (#558), who wrote the TA invitation routes. Second, Fabiha's file splits could have waited for the winter break, like the other split issues (#521 to #536). We kept them this week because `me.py` and the class route files were already over 500 lines.

## Goal evaluation

Based on the merged PRs on main, we met most of the goal. 24 PRs merged: 11 by Eddy, 10 by Mia and 3 by Kaedyn (observed: main log).

- **Met:** every game PR listed as open in week 12 is merged. A Basic game now stays in one building (#474, #475). The OCR queue reads at most 2 photos at once and answers OCR_BUSY when 10 wait (#495, #496, #537). Deleting an account deletes the student's photos, and a daily job purges photos after 90 days (#541, #563). The #18 tests check every route against the spec's Authorization table (#559). We gave the M1 presentation this week. Before it, we rehearsed the slides with timing and tested the live demo with a backup recording (observed: #36 checklist, closed Dec 4). `utils/dep_graph.py --check` passes with all 24 merged (observed: dep_graph --check).
- **Not met:** none of Fabiha's 12 PRs merged. Mia's admin photo rate limit (#565) is still open.
- **Challenges:** we merged late again. Most merges landed on Dec 3 and Dec 6. Fabiha's PRs were stacked eight deep, so a change request on a lower PR held up the ones above it.
- **Plan for next week:** merge the open PRs early in the week, lowest in each stack first.
- **Limitation:** the PR count weighs a 37-line change (#509) the same as a 488-line one (#567). Also, #561 is over the 500-line limit (623 lines). It only moves tests to a new file, line for line.

## Code quality

- **Similar logic implemented multiple times:** By reviewing #541, Mia found that the photo upload and class creation each locked the user and refused a deleted account in their own way. Therefore, Eddy added one shared `lock_active_user`, and both now use it. Account deletion (#541) and the 90-day purge (#563) also share one step that clears a photo. In #493 and #497, Mia's reviews removed copied fixtures and repeated tests.
- **Many dependencies between modules:** `utils/dep_graph.py --check` passes on main: 108 modules, 508 import edges (observed: dep_graph --check). Mia's #568 adds three rules to it. Modules in one group can't import each other in a cycle. A component can't import its own interface. Components don't commit or roll back. The photo route now imports only `game.interface` (#496). `PATCH /me/profile` (#538) and change password (#560) each call one accounts service, so the routes no longer import the accounts internals.
- **Changes in one component require changes elsewhere:** 7 of the 24 merges changed more than one component (observed: PR file lists). Five are the photo flow (#493, #496, #537, #541, #563), which game and verification share by design. In #541 and #563, verification deletes the photo files and game refuses a replay of a purged result. Each part stayed in the component that owns its data. #475 reads each location's building from content, because content owns the building rule. #509 adds game's end time to accounts' export.

Now, the team can confirm that no import breaks the component rules. The repeated user lock found in review is in one place.

## DFD

We updated every DFD this week, based on main as of Dec 6. The README now shows them all (#572, issue #37). The main changes were checking each diagram against main and adding photo deletion.

- **Level 0 (context):** **Updated.** The flows now list what main serves. Flow 6 adds daily challenges and statistics. Flow 9 adds the student list, clue plays and the leaderboard. Flow 14 adds bulk imports.
- **Level 1 (overview):** **Updated.**
  - Added 3.6 Purge old photos, with its flows to D5, D6 and D8 (#541, #563).
  - The student's photo now goes to 2.0 Run game sessions, not 3.0, because game owns the photo flow.
  - Removed D8 → 2.0 and D8 → 3.0. Game only signs the audio link from D4, and verification gets the photo from game.
  - Connected three flows that weren't attached to D1 or D3.
- **Level 2:**
  - 1.0 Manage accounts: **Updated.** 1.9 Anonymise now clears photo records in D6 and deletes photo files in D8 (#541). "Admin panel" is now "admin API". 1.8 Export adds streaks and daily challenges.
  - 2.0 Run game sessions: **Updated.** 2.6 is now "Count photo, finish location", and the student sends the photo to it. 2.9 Record clue plays reads whether the location is still active (#570). Pause, resume, quit, reset and shuffle are drawn.
  - 3.0 Verify sign photos: **Updated.** 2.0 is now its only source of photos. 3.3 is "Re-encode & save photo", 3.5 is "Apply decision table, record result", and 3.6 Purge is new (#563).
  - 4.0 Manage classes & engagement: **Updated.** Added the class staff's leaderboard flows.
  - 5.0 Manage content: (not changed), apart from the loose flows below.
  - In total, we connected 13 flows that weren't attached to any shape.

![DFD Level 0](img/dfd_level0_context.svg)

![DFD Level 1 overview](img/dfd_level1_overview.svg)

![1.0 Manage accounts](img/dfd_level2_manage_accounts.svg)
![2.0 Run game sessions](img/dfd_level2_run_game_sessions.svg)
![3.0 Verify sign photos](img/dfd_level2_verify_sign_photos.svg)
![4.0 Manage classes & engagement](img/dfd_level2_manage_classes_engagement.svg)
![5.0 Manage content](img/dfd_level2_manage_content.svg)

We considered two alternative data flows (AI-suggested):

- **Photo deletion inside 1.0:** account deletion could delete the photo files itself. We put it in 3.6 instead, because verification owns the files. The daily purge then reuses the same step.
- **Photos straight to 3.0:** the student's photo could go to 3.0, as in week 12. We dropped it because main sends it through game, which checks the game state first.

## System architecture

We updated the system architecture diagram this week.

![System architecture](img/system_architecture.svg)

- **Frontend:** the browser client, nginx and their arrows are marked (planned), since M1 has no frontend.
- **Scheduler:** the scheduler container now runs `purge-media` daily at 10:00 UTC, next to `expire-sessions` and `send-emails` (#563).
- **Backend:** the game box lists clue plays and pause, resume, quit, reset and shuffle. The verification box lists the OCR queue and photo purge.
- **Alternative components (AI-suggested):** OCR could run in a separate worker container with a queue such as Redis. We kept the in-process OCR queue (#495), because one API process met the M1 load in the #18 load test (inferred from the load test report).
- **Alternative dependencies (AI-suggested):** the photo route could keep calling verification directly. We dropped it in review of #496, so the route only calls game's interface, and game calls verification.

## Collaboration process

We changed two things. First, issues found by tests go to the owner of the code. The #18 security tests found four routes that let admins in. Mia opened #558 for Kaedyn instead of fixing them in #559. Second, CI now checks more of our rules (#568). A `refactor:` PR gets the refactor label, and a stacked PR can't contain merge commits.

## Next week

We will:

- **Merge** the open PRs early in the week, starting from the bottom of each stack.
- **Start** the winter-break refactors: routes that import only through interfaces, and the file splits.
- **Keep** the diagrams in step with main as the next PRs merge.
