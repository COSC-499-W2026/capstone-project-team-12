# Week 12 Individual Log
### Kaedyn Hindley

# Week 12

### For PR #410 (Audit Log Service):
As part of requirement A27, every change an admin makes (creating staff accounts, deactivating and reactivating them, changing content rights, sending reset links, transferring a class, correcting an email, and exporting or deleting a user's data) needs a lasting record of who did what, and to which user or class.

Therefore, I implemented the `admin_audit_log` table (`AuditEvent` model and migration), the `AuditAction` enum with the nine actions from the spec, and `audit.record(...)` in `app/services/audit.py`, which the admin routes in the later PRs call.

When Mia reviewed the first version, Mia noticed that it did not match the spec. It had one `target_id` with no foreign key, so a reader could not tell whether it pointed at a user or a class. The action list was missing `send_reset_link`, `change_email`, `export_user` and `delete_user`. It also had `ip_address`, `trace_id` and `result` columns that the spec does not have, and `result` recorded refused attempts, which change nothing. Therefore, I split the target into `target_user_id` and `target_class_id`, both with foreign keys, matched the nine actions to the spec, removed the three extra columns, and only record changes that succeed. I also rebased onto main instead of merging main into the branch, and removed the extra "merge heads" migration.

When Mia reviewed it again under the team's tightened review rules, Mia noticed that `list_events`, `MAX_PAGE_SIZE` and a `created_at` index had no caller, since no route reads the audit log, and that `record` converted `action` from a string with two tests that the check constraint test already covered. Therefore, I removed `list_events`, its tests, the index and the conversion, and added `test_record_keeps_order_within_one_transaction` so that the `clock_timestamp()` ordering is still tested.

This data `AuditEvent` uses the input validation to ensure it adheres to the spec's schema: database CHECKs limit `action` to the `AuditAction` values and make `details` a JSON object, and the foreign keys make sure `actor_id`, `target_user_id` and `target_class_id` point at rows that exist.

This data `details` may be vulnerable to keeping personal information after an account is deleted. Therefore, it uses a privacy-based sanitization by referencing users only by ID, as the spec says. There is no IP address column, and the later routes keep emails and usernames out of `details`.

The PR does not contain any temporary workaround because the table and service match the spec. Nothing calls `record` yet, but every admin route added this week does.

The PR only contains small functions that total to 176 lines of code.

I removed the unused `list_events`, `MAX_PAGE_SIZE`, index and string conversion, made `record` a module-level function instead of a class of static methods, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_record_returns_the_stored_row_with_defaults`, `test_record_keeps_every_field_given` and `test_record_keeps_order_within_one_transaction` passed.

I wrote tests to cover abnormal situations involving `test_record_does_not_commit` (the caller owns the transaction, so an entry is only saved if the change it describes is), and they passed.

I checked that these negative cases involving `test_database_rejects_bad_rows` (an unknown action, a `details` value that isn't a JSON object, and missing users or classes for the foreign keys), and they failed as expected with an `IntegrityError` from the database.

Among these tests, all 5 are unit tests, because they call `audit.record` or insert rows directly, with no route involved.

These tests are included in the directory `tests/backend/test_audit_service.py`.

This PR did not break anything else in the system. It only adds a new table, model, service and test file.

### For PR #439 (Admin router and POST /admin/staff):
As part of requirement A27, an admin needs to create a teacher account, with content rights if they choose, and the teacher gets a set-password email (409 EMAIL_TAKEN if the address exists).

Therefore, I implemented the admin router (`/admin`, admin-only for every route) and `POST /api/v1/admin/staff`, which calls `create_teacher` in `accounts/staff.py`. It creates an active staff account with no password, queues a `set_password` email, records a `create_staff` audit entry and returns 201 with the account.

When Mia reviewed the first version, Mia noticed that refused attempts were audited as FAILURE, which needed a savepoint in the service and a `db.commit()` in the route's error path, so the route had transaction logic in `api/v1`. Mia also noticed that several tests were the same test with only the input changed. Therefore, I only record a successful creation, removed the savepoint and the commit in the `except`, and made the content-rights cases, the two 409s and the access checks into parametrized tests.

When Mia and Fabiha reviewed it again, they noticed that `create_teacher` repeated the "taken" checks and the unique-index mapping from `register_account`, and that `admin.py` imported `app.accounts.staff` and `app.accounts.register` directly instead of through `accounts.interface`. Therefore, I moved those steps into one helper, `insert_user`, which sign-up and staff creation both use, and made the router import only `create_teacher` from the interface. Mia then noticed that the rules were tested twice (in `test_register.py` and in the staff tests), so I tested them once at `insert_user` in `test_insert_user.py` and kept one 409 and one 422 per route. I also opened #486 to track the non-blocking notes from the admin PRs.

This data `CreateStaffRequest` uses the input validation to ensure it adheres to the API schema: `email` and `username` are required, `can_manage_content` is an optional boolean, and unknown fields such as `role` get 422, so this route can only make teachers. `insert_user` then trims and lowercases the email and checks both formats, returning 422 VALIDATION_ERROR with the bad field in `details`.

This data (a new account's email and username) may be vulnerable to a race where another request takes the address or username between the check and the insert. Therefore, it uses a security-based sanitization by letting the unique indexes refuse the insert and mapping that error to the same 409, and the whole request rolls back.

This data `details` in the audit entry may be vulnerable to keeping the teacher's email and username after the account is anonymised. Therefore, it uses a privacy-based sanitization by only storing `can_manage_content`; the account row already has the rest.

The system uses a layered, component-based design (routes in `api/v1/`, logic in the accounts component, which routes use only through its `interface.py`). Benefits for using this pattern include:
- Sign-up, staff creation and the later email correction all go through one `insert_user`, so their rules can't drift apart.
- The route only parses the request, calls `create_teacher`, commits once and returns.

The PR does not contain any temporary workaround because the account, the email and the audit entry are all real. The teacher could not set a password until `POST /auth/set-password` was added, which I did in #504.

The PR only contains small functions that total to 207 lines of code.

I moved the duplicated taken checks into `insert_user`, removed a separate `ACCESS_ERRORS` tuple so the router uses `error_responses()` like the other routers, removed the duplicated tests from `test_register.py`, used keyword arguments for `insert_user`, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_admin_creates_a_teacher_and_queues_a_set_password_email` (run once without and once with content rights) passed.

I wrote tests to cover abnormal situations involving `test_an_email_or_username_in_use_in_any_case_is_409_and_nothing_is_added` (including deactivated accounts), `test_an_email_or_username_taken_after_the_check_is_still_409` and `test_create_teacher_does_not_commit`, and they passed.

I checked that these negative cases involving `test_an_email_in_use_is_409_and_nothing_is_written`, `test_invalid_fields_are_422_and_not_audited`, `test_a_badly_formed_field_is_422_with_its_detail` and `test_non_admins_are_403_and_nothing_is_created`, and they failed as expected with 409 EMAIL_TAKEN, 422 VALIDATION_ERROR and 403 FORBIDDEN_ROLE.

Among these tests, `test_a_badly_formed_field_is_422_with_its_detail` and `test_create_teacher_does_not_commit` are unit tests, because they call `insert_user` or `create_teacher` directly. The other tests are integration tests, because they go through the route, the database, the email outbox and the audit log together, or run two transactions at once for the race.

These tests are included in the directories `tests/backend/test_admin_staff_api.py` and `tests/backend/test_insert_user.py`.

This PR did not break anything else in the system. `POST /auth/register` now uses `insert_user`, so the email is also trimmed and a bad field returns `details`; the error codes are the same, and the sign-up tests in `tests/backend/test_register.py` still pass.

### For PR #440 (GET /admin/staff):
As part of requirement A27, an admin needs to list staff and admin accounts with their role, content rights, status and last login, and search them by email.

Therefore, I implemented `GET /api/v1/admin/staff`, which calls `list_staff_accounts` in `accounts/staff.py`. It lists every staff and admin account, deactivated ones too so they can be reactivated, ordered by username (in any case) then id, with the team's shared paging.

When Mia reviewed the PR again under the tightened rules, Mia noticed that the route declared its own page model and query parameters and worked out `has_next_page`, which #403 already provides, imported from `accounts.staff` instead of the interface, and had tests that repeated `test_role_access.py`. Therefore, I used `Page[T]`, `PageParams` and `page_params` from `app/api/pagination.py`, exported `list_staff_accounts` from `accounts.interface`, and removed the duplicate access, 401 and paging tests.

This data `email` (the search text) uses the input validation to ensure it adheres to the API schema: it must be 1 to 254 characters, and `page` and `page_size` are checked by the shared `page_params`. Bad values get 422 VALIDATION_ERROR.

This data `email` may be vulnerable to wildcard injection in the `LIKE` search. Therefore, it uses a security-based sanitization by escaping `%` and `_` (`autoescape=True`), so they match themselves.

The PR does not contain any temporary workaround because it reads real accounts and uses the shared paging.

The PR only contains small functions that total to 89 lines of code.

I replaced my own paging with the shared `Page` and `page_params`, removed the tests that repeated other files, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_a_created_teacher_shows_in_the_staff_list`, `test_the_list_has_every_staff_and_admin_account_by_username_in_any_case` and `test_the_list_can_be_searched_by_part_of_the_email_in_any_case` passed.

I wrote tests to cover abnormal situations involving `test_the_list_is_paged` (including a page past the end, which has no items), and they passed.

I checked that these negative cases involving `test_an_empty_email_search_is_422`, and they failed as expected with 422 VALIDATION_ERROR.

Among these tests, `test_the_list_has_every_staff_and_admin_account_by_username_in_any_case`, `test_the_list_can_be_searched_by_part_of_the_email_in_any_case`, `test_the_list_is_paged` and `test_an_empty_email_search_is_422` are unit tests, because they only exercise the list route. `test_a_created_teacher_shows_in_the_staff_list` is an integration test, because it creates the teacher through `POST /admin/staff` and then finds them through `GET /admin/staff`.

These tests are included in the directory `tests/backend/test_admin_staff_api.py`.

This PR did not break anything else in the system. `POST /admin/staff` now also returns `last_login_at` (always `null` for a new account), which only adds a field.

### For PR #415 (GET /me/profile returns class names and languages):
As part of requirement A24, the student app needs to label its class switcher, but `GET /me/profile` returned `classes` as a list of IDs only.

Therefore, I implemented code so that each active class is returned as an object with its `id`, `name`, `language` and `joined_at` (the first join date). I added `list_active_classes` to the engagement interface and `get_profile_classes` to `accounts/profile.py`, which reads the active classes once and picks `current_class_id` from them.

When Mia reviewed the PR, Mia noticed that `list_active_classes` repeated the filter and order of `get_active_class_ids`, that `_profile` in the route called two services itself, and that a service test repeated the profile route test. Therefore, I made `get_active_class_ids` return the IDs from `list_active_classes`, moved the work into one accounts call, `get_profile_classes`, and removed the duplicate test and the per-end-reason cases, since the query only checks `is_active`.

This data `ProfileResponse` uses the input validation to ensure it adheres to the API schema: every entry in `classes` is a `ProfileClassResponse` with a UUID `id`, a `Language` and a `joined_at` datetime.

This data (the user's classes) may be vulnerable to broken access control (IDOR). Therefore, it uses a security-based sanitization by not taking a user ID at all: the route only returns the classes of the user in the verified access token.

The PR does not contain any temporary workaround because the names and languages come from the real `classes` table through the engagement interface.

The PR only contains small functions that total to 93 lines of code.

I made `get_active_class_ids` reuse `list_active_classes` instead of repeating its query, replaced two service calls in the route with one, moved end-of-line comments onto their own lines, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_profile_lists_each_class_with_its_name_language_and_join_date` and the updated `test_change_class_and_language` passed.

I wrote tests to cover abnormal situations involving `test_profile_keeps_the_first_join_date_of_a_rejoined_class`, `test_profile_leaves_out_ended_enrolments` and `test_profile_falls_back_when_the_current_class_ended`, which I updated to compare class IDs, and they passed.

I checked that these negative cases involving the existing `test_profile_needs_a_signed_in_user` and `test_profile_refuses_an_invalid_token`, and they still failed as expected with 401 NOT_AUTHENTICATED.

Among these tests, none of the new ones are unit tests, and `test_profile_lists_each_class_with_its_name_language_and_join_date` is an integration test, because it goes through the profile route and the engagement component's enrolments and classes.

These tests are included in the directories `tests/backend/test_account_info.py` and `tests/backend/test_profile_api.py`.

This PR did not break anything else in the system. Nothing outside the backend read `classes` yet, so no client needed changing, and the PATCH test now checks the class IDs on their own.

### For PR #445 (Admins deactivate and reactivate staff accounts):
As part of requirement A27, an admin needs to disable a teacher's login and revoke all of their refresh tokens, and allow them to log in again later. Admin and student accounts are refused with 403.

Therefore, I implemented `POST /api/v1/admin/users/{user_id}/deactivate` and `/reactivate`, which call `set_staff_active` in `accounts/staff.py`. Deactivating sets `is_active = false` and revokes every refresh token, so the teacher is signed out on every device. Reactivating lets them sign in again. Each change is recorded in the audit log as `deactivate` or `reactivate`.

When Mia reviewed the first version, Mia noticed that refused attempts were audited as FAILURE or DENIED with a commit in the route's `except`, that the `admin` fixture and `audit_entries` helper were copies of the ones in the staff tests, and that the does-not-commit test spied on `db.commit` by hand. Therefore, I only record a successful change, removed the commit from the route, moved the shared fixtures (plus `login` and `refresh`) into `conftest.py`, and used the existing `transaction_calls` fixture.

When Mia reviewed it again, Mia noticed that the audit entry copied the account's email and username, which would stay after the account is anonymised (#460), and that the routes imported from `accounts.staff` instead of the interface. Therefore, I kept `details` to `{"was_active": ...}` and imported `set_staff_active` from `accounts.interface`.

This data `user_id` uses the input validation to ensure it adheres to the API schema: it must be a UUID, or the request gets 422 VALIDATION_ERROR.

This data (the teacher's refresh tokens) may be vulnerable to a login that is in progress at the same moment as a deactivation, creating a token that is never revoked. Therefore, it uses a security-based sanitization by locking the user row with `lock_user` before the change, so the deactivation waits for the login and then revokes the token it created.

This data `details` may be vulnerable to identifying a deleted user from the audit log. Therefore, it uses a privacy-based sanitization by storing only `was_active`; `target_user_id` already says which account it was.

The PR does not contain any temporary workaround because it uses the existing `is_active` check in `get_current_user` and the existing token revocation.

The PR only contains small functions that total to 100 lines of code.

I merged three service functions with two copies of the refusal code into one `set_staff_active`, shared the test fixtures through `conftest.py` instead of copying them, removed an unused `AppError` import, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_a_deactivated_teacher_is_signed_out_everywhere_and_cannot_sign_in` and `test_a_reactivated_teacher_can_sign_in_again` passed.

I wrote tests to cover abnormal situations involving `test_repeating_an_action_succeeds_and_is_recorded_again`, `test_a_login_in_progress_has_its_token_revoked_by_the_deactivation` and `test_set_staff_active_does_not_commit`, and they passed. I also broke the code on purpose (revoking tokens before taking the lock) to confirm that the race test fails.

I checked that these negative cases involving `test_admin_and_student_accounts_are_refused_and_nothing_is_recorded` and `test_an_unknown_id_is_404_and_nothing_is_recorded`, and they failed as expected with 403 FORBIDDEN_ROLE and 404 USER_NOT_FOUND. After deactivation, refreshing failed with 401 and signing in failed with 403 ACCOUNT_DISABLED.

Among these tests, `test_set_staff_active_does_not_commit` is a unit test, because it calls `set_staff_active` directly. The other tests are integration tests, because they go through the admin routes together with the login and refresh routes, or run a login and a deactivation in two transactions.

These tests are included in the directory `tests/backend/test_admin_user_status_api.py`.

This PR did not break anything else in the system. The staff and audit tests now use the shared fixtures from `tests/backend/conftest.py` and still pass.

### For PR #481 (Invite TA module):
As part of requirement A26, a class owner needs to invite a teaching assistant by email. The invitee must be a staff or student account that isn't already staff of the class or a student in it.

Therefore, I implemented `invite_assistant` in a new `accounts/class_staff.py`, the `class_staff_invitations` table and migration, and the `ta_invitation` email. Inviting again while an invitation is pending returns the same invitation.

When Fabiha reviewed the first version, Fabiha noticed that `invite_assistant` checked whether the class was archived before taking any lock and never locked the class, so an archive committing during the request could still get an invitation and an email. Therefore, I lock the invitee first and then the class (the order joining and archiving use), check the class again under its lock, and added a race test where the archive wins.

When Mia reviewed the PR, Mia noticed that `_is_staff` was a second copy of the class role query, and that inviting called engagement three times and checked the class twice. Therefore, I moved the role lookup into `class_staff.py` as `class_role`, which `accounts.interface` now uses too, and replaced three engagement calls with one, `lock_open_class`, which locks the class and returns its name or raises NOT_FOUND or CLASS_ARCHIVED.

This data `email` (the invitee) uses the input validation to ensure it adheres to the API schema: an unknown email gets 404 USER_NOT_FOUND, an admin account 403 FORBIDDEN_ROLE, the class's own staff 422 VALIDATION_ERROR, and a student of the class 409 TA_SAME_CLASS_CONFLICT.

This data (an invitation) may be vulnerable to a race with archiving the class. Therefore, it uses a security-based sanitization by locking the invitee and then the class in a fixed order and checking the class only under that lock. A partial unique index also allows only one pending invitation per person and class.

The PR does not contain any temporary workaround. Starting the 7 days when the email is sent, and replacing an expired invitation, came in the next PR (#482), as the description said.

The PR only contains small functions that total to 288 lines of code.

I replaced `_is_staff` with the shared `class_role`, replaced three engagement calls with `lock_open_class`, kept `_lock_class` private, removed assertions that other tests already cover, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_invite_stores_a_pending_invitation_and_queues_one_email` and `test_ta_invitation_names_the_class_and_sends_the_invitee_to_the_dashboard` passed.

I wrote tests to cover abnormal situations involving `test_inviting_again_while_pending_returns_the_same_invitation`, `test_an_archive_that_locks_the_class_first_leaves_no_invitation_or_email` and `test_the_database_allows_one_pending_invitation_per_person_and_class`, and they passed.

I checked that these negative cases involving `test_only_staff_and_student_accounts_outside_the_class_staff_can_be_invited`, `test_a_student_of_the_class_is_refused_but_one_from_another_class_can_be_invited` and `test_inviting_to_an_unknown_class_is_not_found`, and they failed as expected with 403 FORBIDDEN_ROLE, 404 USER_NOT_FOUND, 422 VALIDATION_ERROR, 409 TA_SAME_CLASS_CONFLICT and 404 NOT_FOUND.

Among these tests, `test_ta_invitation_names_the_class_and_sends_the_invitee_to_the_dashboard` is a unit test, because it only renders the email template. `test_an_archive_that_locks_the_class_first_leaves_no_invitation_or_email` is an integration test, because it runs the invite and the archive in two real Postgres transactions. The other tests are integration tests, because they go through the accounts service, the engagement interface and the email outbox together.

These tests are included in the directories `tests/backend/test_class_staff_service.py` and `tests/backend/test_email_delivery.py`.

This PR did not break anything else in the system. The role checks in `accounts.interface` now call `class_role`, and the existing role and leaderboard tests still pass.

### For PR #458 (User JSON export):
As part of requirement A21, an admin needs to export a user's data as a JSON file with their profile, class enrolments and TA roles, and each export is recorded in the audit log.

Therefore, I implemented `GET /api/v1/admin/users/{user_id}/export`, which calls `export_user` in a new `accounts/export.py`. It returns the profile (without the password hash), class enrolments, TA roles and owned classes as an attachment named `user-{id}.json` with `Cache-Control: no-store`, and records an `export_user` audit entry.

When Mia and Fabiha reviewed the first version, they noticed that an unknown ID was audited as a FAILURE with a commit in the route's `except`, that the audit entry copied the email and username, and that exporting a teacher left out the classes they own. Therefore, I only record a successful export with the role in `details`, removed the commit from the route, and added `owned_classes` with a test that exports a teacher who owns a class. I also used the shared `admin`, `audit_entries` and `transaction_calls` fixtures, imported from `accounts.interface`, and removed the access and 401 tests that `test_role_access.py` already covers.

This data `user_id` uses the input validation to ensure it adheres to the API schema: it must be a UUID, and an unknown ID gets 404 USER_NOT_FOUND. The document is defined as Pydantic models (`UserExport` and its parts), so only the listed fields are sent.

This data (the exported file) may be vulnerable to being cached by a browser or proxy, leaving a copy of someone's personal data. Therefore, it uses a security-based sanitization by sending `Cache-Control: no-store`, and only an active admin can reach the route.

This data `profile` may be vulnerable to exposing secrets about the account. Therefore, it uses a privacy-based sanitization by leaving out the password hash, refresh tokens and email links, and the audit entry keeps only the role, so it can't identify the account after it is anonymised.

The PR does not contain any temporary workaround. Games, points and photos came in the next PR (#459), as the description said.

The PR only contains small functions that total to 165 lines of code.

I moved the route to the end of the router, removed a test comment about a `/me` export that doesn't exist, used the shared fixtures instead of copies, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_a_student_export_holds_their_data_and_no_one_elses` and `test_a_teachers_export_lists_the_classes_they_own_and_the_ones_they_assist` passed.

I wrote tests to cover abnormal situations involving `test_any_account_can_be_exported_deactivated_ones_too` and `test_export_user_does_not_commit`, and they passed.

I checked that these negative cases involving `test_an_unknown_id_is_user_not_found_and_nothing_is_recorded`, and they failed as expected with 404 USER_NOT_FOUND.

Among these tests, `test_export_user_does_not_commit` is a unit test, because it calls `export_user` directly. The other tests are integration tests, because they go through the export route, the engagement component's enrolments and classes, and the audit log.

These tests are included in the directory `tests/backend/test_admin_user_export_api.py`.

This PR did not break anything else in the system. It adds one route and one service, and the admin router's docstring now names exports as the one read that is recorded.

### For PR #459 (Export user game, points, photos):
As part of requirement A21, the export also needs the user's game sessions and results, points, badges and photos not yet purged.

Therefore, I implemented `list_games_for_export` in a new `game/export.py`, and added `sessions`, `points`, `badges`, `streak`, `daily_challenges` and `photos` to the export. Each game lists its locations in game order, with the row `id` that a location award's `source_ref` names, the `clue_plays` and the student's last GPS position.

When Fabiha reviewed the first version, Fabiha noticed that two shuffles at one position leave two replaced rows, which were sorted by UUID and could come out in the wrong order. Therefore, I narrowed the schema so it only promises that replaced rows come before the live row, since the true order of two replaced rows isn't stored.

When Mia reviewed the PR, Mia noticed that accounts read the game tables directly and copied the game's rule for shuffled rows, that the location row `id`, `clue_plays`, the streak and the daily challenges were missing, and that the two-shuffle test still passed one time in three without the rule. Therefore, I moved the game read into `game/export.py` behind `game.interface`, made `_LIVE` the public `LIVE` so the export uses the game's own rule, added the missing fields, read the streak and challenges through `engagement.interface` with `get_stored_streak` and `list_daily_challenges` (which change and create nothing), and gave the live row the smallest ID so the test fails every time without `LIVE`.

This data `ExportedSessionLocation` may be vulnerable to exposing more than the student's own data. Therefore, it uses a privacy-based sanitization by leaving out the content snapshot (accepted answers, entrance points, clue and recording), which is campus content, and the navigation state, which only the system needs. The test also checks that another student's data stays out.

The system uses a component-based design where each component (game, engagement, accounts) owns its tables and is used by the others through its `interface.py`. Benefits for using this pattern include:
- The rule for rows a shuffle replaced lives only in the game component, so the next change to shuffles can't miss a copy in accounts.
- The streak and challenge reads sit next to the code that writes them.

This PR contains a temporary workaround: `photos` is always `[]`, because photo attempts were not stored yet. `ExportedPhoto` is a provisional shape that whoever builds the photo attempts store can fill in, and the docstrings say so.

The PR only contains small functions that total to 363 lines of code.

I moved the game read out of accounts, replaced a copy of the shuffle rule with `LIVE`, made `locations` a plain required field instead of a default with a `model_copy` workaround, loaded the games into a list before reading their locations so two queries don't share one result set, read the locations of every game in one query, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path test involving `test_a_students_games_and_engagement_are_exported_but_not_another_students` passed.

I wrote tests to cover abnormal situations involving two shuffles at one position (in the same test, with the live row given the smallest ID) and a teacher whose new sections are all empty (in `test_a_teachers_export_lists_the_classes_they_own_and_the_ones_they_assist`), and they passed.

I checked that these negative cases involving another student's games and points, and they were left out of the export as expected.

Among these tests, none are unit tests, and `test_a_students_games_and_engagement_are_exported_but_not_another_students` is an integration test, because it goes through the export route and the game and engagement components together.

These tests are included in the directory `tests/backend/test_admin_user_export_api.py`.

This PR did not break anything else in the system. Renaming `_LIVE` to `LIVE` changed `game/progress.py`, and the existing game tests still pass.

### For PR #482 (Remove teaching assistants and accept invitations):
As part of requirement A26, an owner needs to remove a TA or cancel a pending invitation, and the invitee needs to accept an invitation, with `TA_SAME_CLASS_CONFLICT` checked again on accept. An invitation expires 7 days after its email is sent.

Therefore, I implemented `remove_assistant` and `accept_invitation` in `accounts/class_staff.py`, and changed the email send job so an invitation's 7 days start when its email is sent.

When Fabiha reviewed the PR, Fabiha noticed that if the owner cancelled an invitation while its email was still queued, the send job still sent an "accept or decline" email for an invitation that could no longer be used. Therefore, the send job now checks that the invitation is still pending, skips the email otherwise and marks it failed, and I added `test_an_invitation_cancelled_before_its_email_is_sent_gets_no_email`.

When Mia reviewed the PR, Mia noticed that the branch was not built on #481's head, and that `_Mailer` in the service tests was a copy of `FakeMailer` in the send job tests. Therefore, I rebased onto #481 and moved `FakeMailer` into a shared module, `tests/backend/fake_mailer.py`. I also skip a queued invitation email that doesn't name its invitation, instead of retrying it until it fails.

This data (a TA role) may be vulnerable to a race between accepting an invitation and the invitee joining the class as a student, or the owner removing them. Therefore, it uses a security-based sanitization by locking the invitee and then the class (through `lock_open_class`), re-reading the invitation under the lock and checking `TA_SAME_CLASS_CONFLICT` again, so only one role is left.

The PR does not contain any temporary workaround because remove and accept use the real invitation rows and the existing send job.

The PR only contains small functions that total to 152 lines of code.

I moved the duplicated `FakeMailer` into one shared module, reused `lock_open_class` instead of writing a new lock, made repeating remove or accept change nothing instead of adding special cases, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_accepting_makes_the_invitee_an_assistant_once`, `test_remove_takes_away_an_assistant_and_repeating_it_changes_nothing`, `test_remove_cancels_a_pending_invitation` and `test_the_invitation_email_has_no_link_and_the_7_days_start_when_it_is_sent` passed.

I wrote tests to cover abnormal situations involving `test_accepting_and_joining_at_once_leave_only_one_role` (run in both orders), `test_an_invitation_cancelled_before_its_email_is_sent_gets_no_email`, `test_a_ta_invitation_that_does_not_name_its_invitation_is_not_sent`, `test_remove_leaves_the_owner_and_ignores_unknown_accounts` and `test_staff_changes_leave_the_transaction_to_the_caller`, and they passed.

I checked that these negative cases involving `test_accepting_checks_again_that_the_invitee_is_not_a_student_of_the_class`, `test_only_the_invitee_can_accept_an_open_invitation`, `test_an_invitation_to_an_archived_class_cannot_be_accepted` and `test_removing_from_an_archived_or_missing_class_is_refused`, and they failed as expected with 409 TA_SAME_CLASS_CONFLICT, 404, and 409 CLASS_ARCHIVED.

Among these tests, the tests in `test_class_staff_service.py` other than the race test are unit tests, because they call the accounts service directly. `test_accepting_and_joining_at_once_leave_only_one_role` and the tests in `test_email_sender.py` are integration tests, because they run two transactions at once or go through the email outbox and the send job together.

These tests are included in the directories `tests/backend/test_class_staff_service.py` and `tests/backend/test_email_sender.py`.

This PR did not break anything else in the system. It changed the email send job, so I checked that the existing tests in `tests/backend/test_email_sender.py` still pass with the shared `FakeMailer`.

### For PR #460 (Account anonymization):
As part of requirement A21, an admin needs to delete an account. Deletion anonymises the account, must be confirmed by re-typing the username, is refused while the account owns active classes, and is recorded in the audit log.

Therefore, I implemented `DELETE /api/v1/admin/users/{user_id}`, which calls `anonymise_user` in a new `accounts/anonymise.py`. The user row stays, so the account's games and points still count in class statistics, but the email becomes `deleted-<id>@deleted.invalid`, the username becomes `deleted-user-...`, the password and preferences are cleared, every refresh token is revoked, email tokens and outbox rows are deleted, pending TA invitations are cancelled, and GPS positions are cleared through the game interface.

When Fabiha reviewed the PR, Fabiha noticed that class creation didn't take the user lock, so a teacher could create a class after the deletion's ownership check and leave a deleted account owning an active class. Therefore, `create_class` now locks the teacher and checks they are still active, and I added a two-transaction test for both orders.

When Mia reviewed the PR, Mia noticed that refused deletions were audited with a commit in the route's `except`, that nothing marked the account as deleted so it could be reactivated or deleted again, and that the tests copied the admin fixtures again. Therefore, I only record a successful deletion, made `is_deleted` recognise the `deleted.invalid` address so deactivate, reactivate and delete all return 404 for a deleted account, and used the shared fixtures. Mia then noticed that anyone who knew an account's ID could register its `deleted-<id>@deleted.invalid` address first and make its deletion fail, so I refused that domain in `email_is_valid` in #461, which merged together with this PR.

When Eddy reviewed the `delete_user_photos` signature, Eddy confirmed it and noted that once photo uploads are stored, the student's open game should be ended in `anonymise_user` to avoid a race with an upload in progress. Eddy is implementing the photo deletion as soon as `photo_attempts` merges.

This data `DeleteUserRequest` uses the input validation to ensure it adheres to the API schema: `username` is required and must match the account's username exactly, or the request gets 422 USERNAME_MISMATCH.

This data `username` may be vulnerable to being written to access logs. Therefore, it uses a security-based sanitization by being sent in the JSON body instead of the query string.

This data (the account's email, username, password, positions and tokens) may be vulnerable to identifying or reaching the person after their account is deleted. Therefore, it uses a privacy-based sanitization by replacing or clearing everything that identifies them, revoking every session, and keeping only the role in the audit entry.

This PR contains a temporary workaround: `delete_user_photos` in the verification interface is a stub, because photo attempts were not stored yet and the purge-media job (#94) doesn't exist. Its docstring describes what it will do, and Eddy is filling it in.

The PR only contains small functions that total to 215 lines of code.

I changed the route from `POST .../anonymise` to `DELETE` with 204 as `api-conventions.md` asks, trimmed the tests and docstrings to bring the PR under 500 lines, used the shared fixtures instead of copies, made the tests explicit instead of using an `x and make_user(...)` expression, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_a_student_is_anonymised_and_keeps_their_results` passed.

I wrote tests to cover abnormal situations involving `test_a_class_created_during_a_deletion_never_has_a_deleted_owner` (run in both orders), `test_a_deleted_account_cannot_be_deleted_again_or_reactivated` and `test_anonymise_user_does_not_commit`, and they passed. I also checked that the tests fail if positions aren't cleared, if the owner check is removed, or if `create_class` doesn't lock the teacher.

I checked that these negative cases involving `test_a_refused_deletion_changes_nothing_and_records_nothing` and `test_an_owner_of_an_active_class_is_refused_until_it_is_archived`, and they failed as expected with 404 USER_NOT_FOUND, 403 FORBIDDEN_ROLE, 422 USERNAME_MISMATCH and 409 OWNS_ACTIVE_CLASS.

Among these tests, `test_anonymise_user_does_not_commit` is a unit test, because it calls `anonymise_user` directly. The other tests are integration tests, because they go through the delete route together with the game, engagement and verification interfaces, or run two real transactions.

These tests are included in the directory `tests/backend/test_admin_user_delete_api.py`.

This PR did not break anything else in the system. `create_class` now locks the teacher, so I checked that the existing class creation tests still pass.

### For PR #461 (Anonymization follow-up):
As part of requirement A21, the two proposal test cases need to be written as pytests, and the username prefix and email domain of deleted accounts need to be reserved so no one can look like a deleted account.

Therefore, I wrote the proposal test cases and changed `username_is_valid` to refuse usernames starting with `deleted-` and `email_is_valid` to refuse addresses at `deleted.invalid`, in any case. `GET /admin/staff` now leaves out deleted accounts.

When Mia reviewed the PR, Mia noticed that the badge read called the achievements page's function once per language, that the new test file copied the `admin`, `export` and `delete_user` fixtures and a points helper, and that both test cases repeated checks the export and delete tests already make. Therefore, the badge read moved to #459, I moved the fixtures and one `award_points` helper into `conftest.py`, and I marked the existing tests that already cover each step as the proposal test case, adding the transfer step to the owner test. The new file only keeps the two checks no other test made: a global badge in the export, and class point totals staying the same after a deletion.

This data `username` and `email` use the input validation to ensure they adhere to the API schema: a username starting with `deleted-` or an address at `deleted.invalid` gets 422 VALIDATION_ERROR, for sign-up, staff creation and the email link routes.

This data `email` may be vulnerable to someone registering another account's `deleted-<id>@deleted.invalid` address first, which would make that account's deletion fail. Therefore, it uses a security-based sanitization by refusing the reserved domain in `email_is_valid`.

The PR does not contain any temporary workaround. There was no class transfer route yet, so Test Case 2 transfers a class by moving its owner row; the transfer route came in #506.

The PR only contains small functions that total to 29 lines of code.

I moved the copied fixtures into `conftest.py`, kept one points helper, removed the test cases that repeated other tests, renamed loop variables that hid a local variable and a helper, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_case_1_a_global_badge_is_exported_and_a_deletion_keeps_the_class_points` passed.

I wrote tests to cover abnormal situations involving `test_an_owner_of_an_active_class_is_refused_until_it_is_transferred_or_archived` and a deleted teacher not showing in `GET /admin/staff`, and they passed.

I checked that these negative cases involving a reserved username prefix and a reserved email domain in `test_insert_user.py`, and they failed as expected with 422 VALIDATION_ERROR. The owner test failed as expected with 409 OWNS_ACTIVE_CLASS until the classes were transferred or archived.

Among these tests, the `test_insert_user.py` cases are unit tests, because they call `insert_user` directly. `test_case_1_a_global_badge_is_exported_and_a_deletion_keeps_the_class_points` and `test_an_owner_of_an_active_class_is_refused_until_it_is_transferred_or_archived` are integration tests, because they go through the export and delete routes and the class leaderboard.

These tests are included in the directories `tests/backend/test_privacy_requests.py`, `tests/backend/test_admin_user_delete_api.py`, `tests/backend/test_insert_user.py` and `tests/backend/test_admin_staff_api.py`.

This PR did not break anything else in the system. Registration now refuses the reserved prefix and domain, so I checked that the existing sign-up tests still pass.

### For PR #484 (List, accept and decline TA invitations):
As part of requirement A26, the invited person needs to list their invitations and accept or decline them in the app (`GET /me/invitations`, `POST /me/invitations/{id}/accept` or `/decline`).

Therefore, I implemented `list_invitations` and `decline_invitation` in `accounts/class_staff.py` and a new `app/api/v1/invitations.py` router with the three routes. The list holds the user's pending, unexpired invitations to classes that aren't archived, newest first.

When Fabiha reviewed the PR, Fabiha noticed that retrying an accept after the class was archived returned CLASS_ARCHIVED, even though repeating a successful accept should return 200. Therefore, an already-accepted invitation now returns before the class is checked, and a first-time accept of an archived class is still 409, with a test for both.

When Mia reviewed the PR, Mia noticed that both answer routes wrapped the call in `try/except` with `db.rollback()`, that `list_invitations` called engagement twice per invitation, that `get_open_class_names` was written in `engagement/interface.py` itself, and that the routes made `me.py` grow to 730 lines. Therefore, the routes just call the service and commit, the list reads every class name in one query with `get_open_class_names` in `engagement/classes.py` (re-exported from the interface), and the routes moved into their own router.

This data `invitation_id` uses the input validation to ensure it adheres to the API schema: it must be a UUID, and an invitation that isn't the caller's, or is no longer open, is refused.

This data (another user's invitations) may be vulnerable to broken access control (IDOR). Therefore, it uses a security-based sanitization by only listing and answering invitations whose invitee is the user in the verified access token.

The PR does not contain any temporary workaround because it uses the real invitation rows and class names.

The PR only contains small functions that total to 237 lines of code.

I made accept and decline share the invitation lookup and the "still open" check, replaced two engagement calls per invitation with one query, removed the `try/except` from the routes, removed a route test that the service test already covers, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_the_invitee_lists_and_answers_invitations`, `test_declining_answers_the_invitation_once` and `test_the_list_holds_only_invitations_the_user_can_still_answer` passed.

I wrote tests to cover abnormal situations involving `test_once_the_class_is_archived_only_an_accepted_invitation_can_be_accepted_again` and `test_an_invitation_to_an_archived_class_can_still_be_declined`, and they passed.

I checked that these negative cases involving `test_an_accepted_invitation_cannot_be_declined` and a first-time accept of an archived class, and they failed as expected, the second with 409 CLASS_ARCHIVED.

Among these tests, the tests in `test_class_staff_service.py` are unit tests, because they call the accounts service directly. `test_the_invitee_lists_and_answers_invitations` is an integration test, because it goes through the three routes, the accounts service and the engagement component together.

These tests are included in the directories `tests/backend/test_class_staff_service.py` and `tests/backend/test_class_staff_api.py`.

This PR did not break anything else in the system. It adds a new router and leaves `me.py` the same size as on main.

### For PR #485 (Invite and remove TAs through the class routes):
As part of requirement A26, the class owner needs `POST /teacher/classes/{id}/staff` to invite a TA and `DELETE /teacher/classes/{id}/staff` to remove one. This was the last part of #75.

Therefore, I implemented the two owner-only routes in `app/api/v1/classes.py`. POST returns 201 with the invitation, and DELETE removes a TA or cancels a pending invitation and returns 204.

When Mia reviewed the PR, Mia noticed that both routes wrapped the call in `try/except` with `db.rollback()`, which is not needed because `get_db` closes the session and rolls back anything not committed. Therefore, both routes now just call the service and commit, and the tests use `HTTPStatus`.

This data `EmailRequest` uses the input validation to ensure it adheres to the API schema: a malformed email gets 422 VALIDATION_ERROR.

This data `email` may be vulnerable to being written to access logs. Therefore, it uses a privacy-based sanitization by being sent in the JSON body for DELETE too, so it never appears in a URL.

This data (the class's staff) may be vulnerable to an assistant adding or removing staff. Therefore, it uses a security-based sanitization by allowing only the owner through `require_class_role`.

The PR does not contain any temporary workaround because both routes call the services from #481 and #482.

The PR only contains small functions that total to 83 lines of code.

I removed the `try/except` from both routes, reused `EmailRequest` instead of a new model, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path test involving `test_an_assistant_who_accepted_can_export_participation_until_removed` (invite, accept, export, then remove) passed.

I wrote tests to cover abnormal situations involving an assistant who was removed trying to export again, and they passed.

I checked that these negative cases involving `test_an_assistant_cannot_add_or_remove_staff` (run for POST and DELETE) and the removed assistant's export, and they failed as expected with 403.

Among these tests, `test_an_assistant_cannot_add_or_remove_staff` is a unit test, because it only exercises the two routes' role check. `test_an_assistant_who_accepted_can_export_participation_until_removed` is an integration test, because it goes through the invite, accept, export and remove routes together.

These tests are included in the directory `tests/backend/test_class_staff_api.py`.

This PR did not break anything else in the system. It only adds two routes to `classes.py`.

### For PR #504 (POST /auth/set-password and create-admin command):
As part of requirement A27, a new teacher needs to choose their first password from the emailed set-password link (valid 3 days), which also marks the address verified, and the first admin account needs to be created from the command line.

Therefore, I implemented `POST /api/v1/auth/set-password`, which calls `set_password` in `accounts/email_links.py`, and the `create-admin` command in `app/cli.py`, which calls `create_first_admin`. `set_password` shares `_use_password_link` with `reset_password`.

When Mia reviewed the PR, Mia noticed that the account-state tests for the two links were written twice, that the success tests didn't check that the link was used up or that the route and the command commit, and that the set-password cases set up refresh tokens that `set_password` never touches. Therefore, I made one test parametrized over the link and the account state, passed each link's account rule into `_use_password_link` from its caller, checked `used_at` and `transaction_calls.count("commit")`, and only set up refresh tokens for the reset cases.

This data `SetPasswordRequest` uses the input validation to ensure it adheres to the API schema: `token` and `new_password` are required, and the new password is checked by `validate_password_security`, the same check as sign-up. A password that breaks the rules gets 422 VALIDATION_ERROR and leaves the link unused.

This data `token` may be vulnerable to being reused, or a second set-password link replacing a password the teacher already chose. Therefore, it uses a security-based sanitization by using the link under the user lock in a savepoint, and refusing an unknown, used, expired or wrong-kind link, a deactivated account, or an account that already has a password, all with 400 INVALID_TOKEN.

This data (the admin's password) may be vulnerable to ending up in shell history or the process list. Therefore, it uses a security-based sanitization by asking for it twice at a hidden prompt instead of taking it as an argument.

The PR does not contain any temporary workaround because both reuse the existing link, password and account code. A set-password email still queued after the password is set is still sent and its link refused; skipping it would have taken the PR past 10 files, so I listed it under "Not in this PR".

The PR only contains small functions that total to 152 lines of code.

I shared `_use_password_link` between the two links, merged the duplicated account-state tests into one parametrized test, renamed `test_reset_password.py` to `test_password_links.py` since it now covers both links, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_a_set_password_link_sets_the_first_password_once`, `test_the_command_creates_an_admin_who_can_use_the_admin_api` and the existing `test_a_reset_link_sets_the_new_password_once` passed.

I wrote tests to cover abnormal situations involving `test_a_rejected_password_doesnt_use_the_link_up` and `test_a_dead_link_is_refused_before_the_password_is_hashed` (both now run for both links), and they passed.

I checked that these negative cases involving `test_a_link_the_account_cant_use_is_invalid_and_changes_nothing` and `test_a_refused_command_creates_nothing_and_says_why` (passwords that differ, a weak password, a bad or taken email or username, and an admin that already exists), and they failed as expected with 400 INVALID_TOKEN and with the command exiting 1.

Among these tests, `test_a_refused_command_creates_nothing_and_says_why` is a unit test, because it only runs the command. `test_the_command_creates_an_admin_who_can_use_the_admin_api` and the tests in `test_password_links.py` are integration tests, because they go through the command or the link route together with the login route, the admin API or the email tokens.

These tests are included in the directories `tests/backend/test_password_links.py`, `tests/backend/test_create_admin.py` and `tests/backend/test_email_service.py`.

This PR did not break anything else in the system. `reset_password` now shares `_use_password_link` and behaves as before, and `cli.py` uses argparse subcommands while still listing the scheduled jobs in `COMMANDS`, which the crontab test checks.

### For PR #505 (PATCH /admin/users/{id} for content rights and email correction):
As part of requirement A27, an admin needs to change a teacher's content rights, or correct any account's email. The corrected address counts as verified, since the admin has checked the user's identity.

Therefore, I implemented `PATCH /api/v1/admin/users/{user_id}`, which calls `update_user` in `accounts/staff.py`. It changes content rights (staff only), corrects the email, or both. A corrected email is verified, and unused verify, reset, set-password and change-email links stop working. I also finished items 1 and 3-6 of #486.

When Mia reviewed the PR, Mia noticed that a deleted account's email could be corrected, putting a real address back on an anonymised row, that `_correct_email` repeated `insert_user`'s email checks, and that one test case repeated another. Therefore, I added `lock_account`, which locks the user and returns 404 for an unknown or deleted account and is shared by deactivating, deleting and this route, moved the email checks into `stored_email`, `refuse_taken_email` and `taken_as_409` in `register.py`, and removed the repeated case. Mia and Fabiha then noticed that nothing checked that the route commits, so I added a `transaction_calls` check to the content-rights test.

This data `UpdateUserRequest` uses the input validation to ensure it adheres to the API schema: at least one of `email` and `can_manage_content` must be sent, unknown fields are refused, and the email is trimmed, lowercased and checked with the same rules as sign-up (now capped at 254 characters). Bad input gets 422 VALIDATION_ERROR.

This data `email` may be vulnerable to an old link being used by whoever owns the old (possibly mistyped) address. Therefore, it uses a security-based sanitization by invalidating every unused email link when the address changes. Every check also runs before the first write, so a refused request changes nothing.

This data `details` in the audit entries may be vulnerable to keeping the old and new addresses after the account is anonymised. Therefore, it uses a privacy-based sanitization by only storing `address_changed` and `was_verified`.

The PR does not contain any temporary workaround because it uses the shared lookup, email checks and link invalidation.

The PR only contains small functions that total to 235 lines of code.

I moved the email checks into helpers shared with `insert_user`, added `lock_account` instead of a third copy of the account lookup, removed the length limits from `CreateStaffRequest` that copied `insert_user`'s rules (#486 item 1), and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_content_rights_take_effect_on_the_next_request` and `test_a_corrected_address_counts_as_verified` (run with a new address and with the same address) passed.

I wrote tests to cover abnormal situations involving `test_an_address_taken_after_the_check_is_409_too` and `test_update_user_does_not_commit`, and they passed.

I checked that these negative cases involving `test_a_refused_change_changes_and_records_nothing` (a deleted account, an admin account, content rights for a student, a badly formed address, an empty body and a taken address) and `test_an_unknown_id_is_404`, and they failed as expected with 404 USER_NOT_FOUND, 403 FORBIDDEN_ROLE, 422 VALIDATION_ERROR and 409 EMAIL_TAKEN.

Among these tests, `test_update_user_does_not_commit` is a unit test, because it calls `update_user` directly. The other tests are integration tests, because they go through the PATCH route together with a content route, the email links or the audit log, or run two transactions for the race.

These tests are included in the directories `tests/backend/test_admin_user_update_api.py`, `tests/backend/test_insert_user.py` and `tests/backend/test_admin_user_status_api.py`.

This PR did not break anything else in the system. Deactivating and deleting now use `lock_account`, and the existing tests in `tests/backend/test_admin_user_status_api.py` and `tests/backend/test_admin_user_delete_api.py` still pass.

### For PR #507 (GET /admin/users and POST /admin/users/{id}/reset-link):
As part of requirement A27, an admin needs to look up any account to correct its email, and send a one-time password reset link to a user who has lost access.

Therefore, I implemented `GET /api/v1/admin/users`, which calls `find_accounts` to search accounts of any role by part of the address or username, and `POST /api/v1/admin/users/{user_id}/reset-link`, which calls `send_reset_link`. It queues a reset email, or a new set-password email for an account that never had a password, and records a `send_reset_link` audit entry. I also finished #486 item 2: a blank search on `GET /admin/staff` is now 422 instead of listing every account.

When the PR was reviewed, the reviewers noticed that deleted accounts showed up in the new search, and that sending a link to a deleted account returned 422 instead of 404. Therefore, I moved the deleted-account filter into `_page`, which both searches share, and started `send_reset_link` with `lock_account`. In the second review, they asked for a check that the route commits, so I added it.

This data `q` (the search text) uses the input validation to ensure it adheres to the API schema: it must be 1 to 254 characters and contain a character that isn't a space (`SEARCH_PATTERN`), or the request gets 422 VALIDATION_ERROR.

This data (a reset link) may be vulnerable to being sent to an address that isn't the user's. Therefore, it uses a security-based sanitization by refusing an unverified address with 422, so the admin corrects the address first, and refusing admin and deactivated accounts. A reset email adds nothing while one is still waiting.

The PR does not contain any temporary workaround because both routes use the existing email service and shared search code.

The PR only contains small functions that total to 186 lines of code.

I made `list_staff_accounts` and `find_accounts` share `_search_term` and `_page` instead of repeating the query, renamed `StaffPage` to `AccountPage` since it now holds any role, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_a_reset_link_sets_a_new_password_once`, `test_an_account_that_never_had_a_password_gets_a_set_password_link` and `test_accounts_of_any_role_are_found_by_address_or_username` passed.

I wrote tests to cover abnormal situations involving `test_send_reset_link_does_not_commit`, and they passed.

I checked that these negative cases involving `test_a_refused_link_queues_and_records_nothing` (an admin, a deleted, a deactivated and an unverified account), `test_an_unknown_id_is_404`, `test_non_admins_are_403_and_no_mail_is_queued` and `test_a_blank_search_is_422` (for both searches), and they failed as expected with 403 FORBIDDEN_ROLE, 404 USER_NOT_FOUND and 422 VALIDATION_ERROR.

Among these tests, `test_send_reset_link_does_not_commit` is a unit test, because it calls `send_reset_link` directly. `test_a_reset_link_sets_a_new_password_once` is an integration test, because it goes through the admin route, the email outbox, the reset-password route and the login route. The other tests only exercise the admin routes.

These tests are included in the directories `tests/backend/test_admin_reset_link_api.py` and `tests/backend/test_admin_user_lookup_api.py`.

This PR did not break anything else in the system. `GET /admin/staff` now shares `_page` with the new search, and the existing staff list tests still pass.

### For PR #506 (POST /admin/classes/{id}/transfer):
As part of requirement A27, an admin needs to transfer a class to another teacher, for example when its teacher leaves.

Therefore, I implemented `POST /api/v1/admin/classes/{class_id}/transfer`, which calls `transfer_class` in `accounts/class_staff.py`. The new teacher becomes the owner and the previous owner loses access. Students keep playing, and the class keeps its assistants and the invitations already sent. A TA of the class who becomes its owner is promoted, and their pending invitation is cancelled. The transfer is recorded as `transfer_class`, with the previous owner's ID in `details`.

When Mia reviewed #505, Mia noted that this PR needed the same account lookup as #505. When this PR was reviewed, the review asked to refuse a deleted new owner, to check that the route commits once, and to give each test case only the setup it uses. Therefore, I used the shared `lock_account`, so a deleted new owner gets 404 USER_NOT_FOUND, added the commit check, and trimmed the test setup.

This data `TransferClassRequest` uses the input validation to ensure it adheres to the API schema: `new_owner_id` is a required UUID and unknown fields are refused. A student or admin new owner gets 403 FORBIDDEN_ROLE, and a deactivated new owner or the current owner gets 422 VALIDATION_ERROR.

This data (the class's owner) may be vulnerable to a race with the new owner accepting an invitation to the same class. Therefore, it uses a security-based sanitization by locking the new owner and then the class, as accepting does, so the accept either finishes first and the assistant is promoted, or finds its invitation cancelled. The old owner row is deleted before the new one is added, so the one-owner-per-class index is never broken.

The PR does not contain any temporary workaround because it uses the existing class staff rows, `lock_open_class` and the audit service.

The PR only contains small functions that total to 130 lines of code.

I reused `lock_account` and `lock_open_class` instead of new lookups, promoted an existing assistant with one `on_conflict_do_update` insert instead of a separate check, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path test involving `test_the_new_teacher_owns_the_class_and_the_old_owner_loses_it` passed.

I wrote tests to cover abnormal situations involving `test_an_assistant_or_invitee_who_becomes_owner_is_only_the_owner` (run for an assistant and for a pending invitee) and `test_transfer_class_does_not_commit`, and they passed.

I checked that these negative cases involving `test_a_refused_transfer_changes_and_records_nothing` (an unknown class, an unknown or deleted user, a student, an admin, a deactivated teacher, the current owner and an archived class) and `test_non_admins_are_403_and_the_owner_stays`, and they failed as expected with 404 NOT_FOUND, 404 USER_NOT_FOUND, 403 FORBIDDEN_ROLE, 422 VALIDATION_ERROR and 409 CLASS_ARCHIVED.

Among these tests, `test_transfer_class_does_not_commit` is a unit test, because it calls `transfer_class` directly. `test_the_new_teacher_owns_the_class_and_the_old_owner_loses_it` and `test_an_assistant_or_invitee_who_becomes_owner_is_only_the_owner` are integration tests, because they go through the transfer route, the class staff rows, the invitations and the audit log together. The other tests only exercise the transfer route.

These tests are included in the directory `tests/backend/test_admin_class_transfer_api.py`.

This PR did not break anything else in the system. It adds one route and one service function, and uses the same `lock_account` as #505, so only one copy remains.
