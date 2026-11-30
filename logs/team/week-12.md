# Week 12 Team Log (Nov. 23 - Nov. 29)

Authors: Kaedyn Hindley

## Goal

This week, we decided to focus on merging the PRs left open in week 11, with the goal of having every account feature on main by Nov 29. That meant the admin API (A27), account export and deletion (A21) and TA invitations (A26). We also planned to act on two pieces of feedback: Basic games stay in one building (client), and clue plays are recorded (professor). Finally, we planned to update the DFDs and the system architecture.

## Work distribution

Only PRs merged into `origin/main` between Nov 23 and Nov 29 count as merged. Sizes are the diff each merge added to main. Details are in each person's individual log.

- **Mia** focused on the repeated-code refactors (#400, #354), recording clue plays (#436) and storing when a game ended (#348).
  - *Merged:* 9 PRs, 69 files, +1,041/-568: #401, #402, #403, #404, #442, #446, #465, #470 and #471. See `logs/MiaKuang/week-12.md`.
  - *Not merged yet:* Basic games in one building (#474 / #475, issues #433, #434), the #348 follow-ups (the end time in the account export, and resets counted by end time), and require_player on game routes (#480, issue #450).
- **Eddy** focused on the request-body limit and the two-phase photo upload with Idempotency-Key replays (A10).
  - *Merged:* 8 PRs, 43 files, +3,197/-277: #296, #304, #487, #488, #490, #491, #510 and #492. #487 and #488 were stacked under #490 and reached main in #490's merge. See #514.
  - *Not merged yet:* the A10 OCR queue, removing the old one-call photo steps, the photo race tests and two A18 branches.
- **Fabiha** focused on the class join and class management follow-ups (A5, A6, A17), the last achievements and personal statistics (A12), and clue-play reporting (A16).
  - *Merged:* 19 PRs, 77 files, +2,573/-564: #418, #419, #421, #422, #423, #424, #425, #426, #428, #429, #430, #432, #447, #448, #501, #466, #467, #502 and #503. See `logs/FabihaAfifa/week-12.md`.
  - *Not merged yet:* none.
- **Kaedyn** focused on the admin API (A27), account export and anonymisation (A21) and TA invitations (A26).
  - *Merged:* 17 PRs, 113 files, +5,972/-500: #410, #439, #440, #445, #504, #505, #506, #507 (A27 parts 1 to 8), #458, #459, #460, #461 (A21 parts 1 to 4), #481, #482, #484, #485 (A26 parts 1 to 4) and #415 (profile fix).
  - *Not merged yet:* none. Every branch Kaedyn pushed this week is on main.

We considered two other workload distributions. Kaedyn's last A27 PRs could have been stacked on each other. Instead, each one branched off main, except #507, which needed #505's account model. The cost was one copied helper (`lock_account`) between #505 and #506, which was removed when the second one merged.

## Goal evaluation

Based on the merged PRs on main, we met most of the goal. 53 PRs were merged: 19 by Fabiha, 17 by Kaedyn, 9 by Mia and 8 by Eddy.

- **Met:** every PR listed as open in week 11 is merged. A21, A26 and A27 are on main, so Kaedyn met the Nov 29 deadline from week 11, and no work moves to the rest of the team. Clue plays are counted per location (#442) and reported to teachers (#447, #448, #501). A photo upload no longer holds a database lock during OCR, and a repeated upload returns its first result (#492).
- **Not met:** Basic games in one building (#474 / #475, issues #433, #434) is not merged. We did not merge early in the week: 22 of the 53 PRs merged on Nov 29, the last day.
- **Challenges:** the stacks were long and depended on each other, so most of them merged in one evening. Fabiha's CI run on #466 failed once because the self-hosted runner's PostgreSQL ran out of disk space.
- **Plan for next week:** merge the open branches above early in the week, then the work in Next week.
- **Limitation:** the open lists come from branches that are not on main, so a branch that was dropped without a PR could appear in them. The PR count also weighs a 3-line fix (#466) the same as a 496-line feature (#460).

## Code quality

- **Similar logic implemented multiple times:** Mia's duplicate-code scan (#400) and the A23 review (#354) found repeated game errors, class name checks, staff lookups, page parameters and badge helpers. Therefore, Mia merged #402, #403, #404 and #446, which put each in one place. Kaedyn's `GET /admin/staff` (#440) reuses the shared page type from #403 instead of its own. Eddy's photo phases share one game lookup (`lock_game`) and one set of photo test fixtures (`verification_fixtures.py`).
- **Many dependencies between modules:** `utils/dep_graph.py --check` passes on main at the end of the week. The photo route now imports only `game.interface` and `verification.interface` (#492). Mia's #465 and #470 move clue plays and ending class games behind the game interface, so the class routes no longer change game rows themselves.
- **Changes in one component require changes elsewhere:** 13 of the 53 merges changed more than one component. In the features, the other component only gained a function for its own data, reached through its interface. A21's export (#459) and anonymisation (#460) need every component's rows, so each component exports or clears its own part. The refactors (#402, #446, #470) moved code to the component that owns it. Fabiha moved three route workflows into engagement services (#467, #502, #503), so the routes only check access, call the service and commit.

Now, the team can confirm that the repeated code tracked in #354 and #400 is gone and no import breaks the component rules. Features that touch every component's data, like A21, still change several components by design.

## DFD

We updated the DFDs this week, based on main as of Nov 25. The main change was checking every diagram against the course notation: processes are circles named verb + noun, data stores are open-ended boxes, flows are one-way arrows with noun labels, and a store or entity has the same name on every level.

- **Level 0 (context):** **Updated.** Flow 2 lists access code, profile, password and class changes. Flow 7 adds password changes (#325). "Email System" is now "Email Provider", matching the architecture.
- **Level 1 (overview):** **Updated.**
  - The processes are now 1.0 Manage accounts, 2.0 Run game sessions, 3.0 Verify sign photos, 4.0 Manage classes & engagement and 5.0 Manage content.
  - 21 two-way arrows were split into two one-way arrows with their own labels.
  - Eight flows were added so Level 1 matches Level 2, for example 1.0 → D3 "TA invitations, class staff, class owner" (A26) and 3.0 → D8 "Photo files".
- **Level 2:**
  - All five titles and file names now lead with the Level 1 process.
  - Four flows that weren't attached to a shape are now connected (1.0 flows 11 and 58, 2.0 flows 13 and 35), and four verb labels became nouns.
  - 1.0 Manage accounts: **Updated** (change password, #325: the new hash, revoked tokens and links, the refresh cookie and its errors, and a D2 copy for cancelled reset emails).
  - 5.0 Manage content: 5.4 is renamed "Import content in bulk".
  - 2.0 Run game sessions: **Updated** (added 2.9 Record clue plays).
  - 4.0 Manage classes & engagement: flow 38 changed from "Location names" to "Room labels (class owners only)".
  - 3.0 Verify sign photos: only the title, label and loose-flow fixes above.
- **Same names everywhere:** D3 is "Classes & TAs" and D4 is "Content & Audio Reports" on every level.

![DFD Level 0](img/dfd_level0_context.png)

![DFD Level 1 overview](img/dfd_level1_overview.png)

![1.0 Manage accounts](img/dfd_level2_manage_accounts.png)
![2.0 Run game sessions](img/dfd_level2_run_game_sessions.png)
![3.0 Verify sign photos](img/dfd_level2_verify_sign_photos.png)
![4.0 Manage classes & engagement](img/dfd_level2_manage_classes_engagement.png)
![5.0 Manage content](img/dfd_level2_manage_content.png)

We considered three alternative data flows:

- **TA data:** it could have gone in D1 with the accounts. We kept it in D3 because a TA is a class membership.
- **OCR in one transaction:** the photo route could have kept running OCR inside one transaction. We dropped it because the game would stay locked for the whole OCR run (about 3.6 s per photo), so the student couldn't pause, shuffle or quit meanwhile.
- **Email correction (#505):** we considered marking the new address unverified, as one line of the spec says. We followed the other spec line instead: the corrected address counts as verified, and links sent to the old address stop working.

## System architecture

We updated the system architecture diagram this week.

![System architecture](img/system_architecture.png)

- **Media storage:** "Media volume (D8)" is now "Media storage (D8, Docker volume)", matching the DFDs.
- **Links:** each component box now opens its Level 2 diagram under the new process name, for example "→ DFD L2: 1.0 Manage accounts".
- **Still to do:** `ended_at`, the request-body limit (#296) and the `create-admin` command (#504) aren't drawn yet.
- **Alternative dependencies:** in the first version of #491 and #492, the photo route called game's and verification's building blocks itself. We dropped it in review because game owns the photo flow (#464), so the route now calls only the phases through the interfaces.

## Collaboration process

We changed one small thing: the PR template now lists `refactor:` and `style:` title types, so those PRs get a type label too (#446).

## Next week

We will:

- **Merge** Basic games in one building (#474 / #475, issues #433, #434), the #348 follow-ups, require_player on game routes (#480, issue #450), the A10 OCR queue and the A18 branches early in the week, before the M1 submission on Dec 6.
- **Update** the diagrams for `ended_at`, the request-body limit and `create-admin`.
