# Week 13 Individual Log
### Kaedyn Hindley

# Week 13

### For PR #560 (Move change-password logic into the accounts service):
As a follow-up to requirement B24 (#325), issue #456 asked for the change password logic to move out of the route. Every other accounts flow (login, reset, set-password) keeps its work in a service and leaves the router thin, but `POST /api/v1/me/password` did everything inside `change_password` in `api/v1/me.py`.

Therefore, I implemented `change_password(user, current_password, new_password, db)` in `accounts/email_links.py`, next to `reset_password`, and exported it from `accounts.interface`. It does the same steps in the same order: check the current password, check the new password's rules, hash it with bcrypt before taking the lock, lock the user, store the new hash, cancel a waiting reset email, invalidate unused reset and set-password links, revoke every refresh token and return a new one. The route now only parses the request, calls the service, commits, sets the refresh cookie and returns `StatusResponse`, which I moved into a new `api/v1/schemas.py` so `me.py` no longer imports from `api/v1/email_links.py`. The service is in `email_links.py` rather than `password.py` because `email_links` already imports `password`, so the other way round would be a circular import.

When Eddy reviewed the PR, Eddy found two race conditions that were already in the old route and came across with the move. If an admin deactivated the account while bcrypt ran, the change still went through and issued a new refresh token, which worked again once the account was reactivated. And if an admin corrected the user's email during the request, the current password was looked up by the old email, so a correct password got 401 INVALID_CREDENTIALS. Therefore, I fixed both in this PR instead of a follow-up: after `lock_user`, a deactivated account now gets 403 ACCOUNT_DISABLED before anything is written, and I added `matched_password_hash` to `accounts/password.py`, so the current password is checked against the signed-in user's own row instead of a lookup by email. Eddy also noticed that `revoke_all_refresh_tokens` in `accounts.interface` was left with no caller in the app, and that the `email_links.py` module docstring said every request "gets the same answer", which isn't true for a password change. Therefore, I removed the wrapper, moved its note about locking the user first onto `revoke_refresh_tokens`, pointed `test_login.py` at `revoke_refresh_tokens`, and limited that docstring paragraph to the email flows. Eddy also asked whether `set_refresh_cookie` belongs in the interface, so I explained in the PR description why it is exported and left that for the team to decide. After #472 merged, the PR conflicted with main in the imports of `me.py`, so I rebased onto main and kept both sides.

This data `ChangePasswordRequest` uses the input validation to ensure it adheres to the API schema: `current_password` and `new_password` are both required and at most 200 characters. `validate_password_security` then applies the sign-up rules to the new password, and a new password that breaks them or is the same as the current one gets 422 VALIDATION_ERROR.

This data `current_password` may be vulnerable to being checked against the wrong account row when an admin changes the user's email during the request. Therefore, it uses a security-based sanitization by checking it against the signed-in user's own row, read by ID, with `matched_password_hash`. If the hash changes while bcrypt runs, the request is still refused once the user is locked.

This data (the new refresh token) may be vulnerable to outliving a deactivation that happens while the new password is hashed. Therefore, it uses a security-based sanitization by checking `is_active` again after the user row is locked, so a deactivated account gets 403 ACCOUNT_DISABLED and no password or token is saved.

The system uses a layered, component-based design (routes in `api/v1/`, logic in the accounts component, which routes use only through its `interface.py`). Benefits for using this pattern include:
- `me.py` no longer imports `accounts.password`, `accounts.email_links`, `accounts.tokens`, `EmailService` or `lock_user`, so it adds nothing to the direct imports #464 is removing.
- The password change can be tested and reused without going through the route.

The PR does not contain any temporary workaround because the service reuses the existing `validate_password_security`, `hash_password`, `lock_user`, `cancel_waiting_reset_mail`, `EmailService.invalidate_user_tokens` and `revoke_refresh_tokens`.

The PR only contains small functions that total to 127 lines of code.

I moved the logic out of the route without changing its order, removed the unused `revoke_all_refresh_tokens` wrapper, moved `StatusResponse` into a shared `schemas.py` so two routers don't define or import it from each other, removed the test that faked a password lookup finding no account (that case can no longer happen, and `test_a_wrong_current_password_changes_nothing` already covers the 401), and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_the_new_password_replaces_the_old_one`, `test_other_sessions_end_and_this_one_gets_a_new_refresh_token`, `test_the_new_cookie_is_the_sign_in_cookie`, `test_a_reset_mail_still_waiting_is_not_sent` and `test_links_sent_before_the_change_stop_working` passed.

I wrote tests to cover abnormal situations involving `test_an_email_corrected_during_the_request_doesnt_refuse_the_password` (the email changes after the request has read the user), and it passed.

I checked that these negative cases involving `test_an_account_deactivated_during_the_request_gets_no_new_session` (the account is deactivated while the new password is hashed) and `test_a_disabled_account_cant_change_its_password`, and they failed as expected with 403 ACCOUNT_DISABLED, with the old password kept and no refresh token created. `test_a_wrong_current_password_changes_nothing` failed as expected with 401 INVALID_CREDENTIALS, and `test_the_current_password_cant_be_the_new_one` and `test_a_new_password_that_breaks_the_rules_changes_nothing` failed as expected with 422 VALIDATION_ERROR.

Among these tests, `test_an_email_corrected_during_the_request_doesnt_refuse_the_password`, `test_an_account_deactivated_during_the_request_gets_no_new_session` and `test_a_disabled_account_cant_change_its_password` are unit tests, because they only exercise the change password route. `test_the_new_password_replaces_the_old_one`, `test_other_sessions_end_and_this_one_gets_a_new_refresh_token`, `test_a_reset_mail_still_waiting_is_not_sent`, `test_links_sent_before_the_change_stop_working`, `test_a_wrong_current_password_changes_nothing`, `test_the_current_password_cant_be_the_new_one` and `test_a_new_password_that_breaks_the_rules_changes_nothing` are integration tests, because they also go through the login and refresh routes or the email service.

These tests are included in the directory `tests/backend/test_change_password.py`.

This PR did not break anything else in the system. Login still uses `verified_password_hash`, which now calls `matched_password_hash`, and the route's OpenAPI entry is unchanged. After the rebase, the tests in `test_change_password.py`, `test_login.py`, `test_email_links.py` and `test_current_class.py` passed, along with `mypy` and the dependency check.

### For PR #561 (Split the refresh-race tests out of test_login.py):
As part of the team's rule that no file is over 500 lines (#527), `tests/backend/test_login.py` needed to be split. It was 522 lines and mixed quick API tests with multi-threaded lock tests.

Therefore, I moved the tests that run refreshes, logins and password resets at the same time, each in its own committed transaction, into a new `tests/backend/test_login_refresh_races.py`, with their helpers (`_committed_student`, `_InThread`, `_blocked`, `_tokens`, `_wait` and `_backend_is_waiting_on_a_lock`). `test_login.py` keeps the basic login, refresh, revoke, disabled-account and cookie tests, and its imports are trimmed to the ones it still uses. It is now 219 lines, and the new file is 311.

When Eddy reviewed the PR, Eddy compared the deleted lines with the new file and confirmed they matched. Eddy noticed that the docstring of `test_refreshes_sent_at_once_rotate_only_once` compared it with "the savepoint session the other tests use", which was true in `test_login.py` but not in the new file, where every test commits its own transactions. Therefore, I changed it to say the savepoint `db` session can't run two at once. Eddy's other two points, that this test's threads can keep pytest from exiting and that it copies the `run_together` and `_committed_student` helpers, were already on main before the move, so they were left for a separate issue to keep this PR a pure move.

The PR does not contain any temporary workaround because it contains no code logic, only tests that were moved unchanged.

The PR only contains small functions that total to 315 lines long.

I moved the tests without changing them, removed every import from `test_login.py` that only the moved tests used, kept one copy of each helper in the new file, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the happy path tests involving `test_login_returns_working_tokens`, `test_refresh_rotates_tokens` and `test_revoke_tokens` in `test_login.py`, and `test_refreshes_sent_at_once_rotate_only_once` in the new file, passed.

I wrote tests to cover abnormal situations involving `test_a_reset_revokes_the_token_a_refresh_or_login_is_creating` (run once for a refresh and once for a login), and they passed.

I checked that these negative cases involving `test_a_login_checked_before_a_reset_is_refused_after_it` and `test_a_refresh_waits_for_a_reset_without_deadlocking`, and they failed as expected with 401 INVALID_CREDENTIALS and 401 NOT_AUTHENTICATED.

Among these tests, none of the moved tests are unit tests. `test_refreshes_sent_at_once_rotate_only_once`, `test_a_reset_revokes_the_token_a_refresh_or_login_is_creating`, `test_a_login_checked_before_a_reset_is_refused_after_it` and `test_a_refresh_waits_for_a_reset_without_deadlocking` are integration tests, because each one runs several committed transactions in separate threads against the database and checks how their locks interact.

These tests are included in the directories `tests/backend/test_login.py` and `tests/backend/test_login_refresh_races.py`.

This new test PR did not break anything else in the system. It only moves tests, and the same 22 tests (17 + 5) run before and after the split.

### For PR #569 (Refuse admins on the teacher class list and TA invitation routes):
As part of the security tests in #18, every route must answer as the spec's Authorization table says. While writing them, I found that four routes only checked that the user was signed in (#558). Admins don't play and are never class staff, and every other route an admin shouldn't use answers 403 FORBIDDEN_ROLE, but here an admin got `200 []` from `GET /teacher/classes` and `GET /me/invitations`, and 404 NOT_FOUND from accepting or declining an invitation.

Therefore, I implemented code so that `GET /teacher/classes`, `GET /me/invitations`, `POST /me/invitations/{id}/accept` and `POST /me/invitations/{id}/decline` get the user from `require_player` instead of `get_current_user`, so an admin gets 403 FORBIDDEN_ROLE. Each route's description now says so, and `HTTPStatus.FORBIDDEN` is added to its `error_responses`, so the OpenAPI document lists the 403.

This data (the signed-in user's role) uses the input validation to ensure it adheres to the spec's Authorization table: `require_player` refuses only admins, so students (TAs included) and staff can use the four routes as before.

This data `invitation_id` may be vulnerable to revealing whether an invitation exists to an account that should not be using the route. Therefore, it uses a security-based sanitization by running the role check before the invitation is looked up, so an admin gets the same 403 for any ID. Nothing leaked before this change, because an admin can't own a class or be invited, but the routes were inconsistent with the rest of the API.

The PR does not contain any temporary workaround because it uses the existing `require_player` dependency that the game and profile routes already use.

The PR only contains small functions that total to 56 lines of code.

I reused `require_player` instead of adding a new role check, parametrized one test over the three invitation routes instead of writing three, and ran `ruff format` and `ruff check` to ensure that my feature contribution does not contain any of the following:
- hardcoded values
- duplicate code
- dead code
- unnecessary function calls
- excessive conditional logic
- deep nesting
- high cyclomatic complexity
- classes/modules/functions with many unrelated responsibilities

The functionality works correctly because the existing happy path tests involving `test_the_invitee_lists_and_answers_invitations` and the class listing tests in `test_teacher_class_listing.py` passed unchanged, so students, TAs and staff are not affected.

I wrote tests to cover abnormal situations involving accepting or declining an invitation ID that doesn't exist as an admin (in `test_an_admin_cannot_list_or_answer_invitations`), which returns 403 instead of 404 because the role check runs first, and they passed.

I checked that these negative cases involving `test_admin_cannot_list_classes` and `test_an_admin_cannot_list_or_answer_invitations` (run for the list, accept and decline routes), and they failed as expected with 403 FORBIDDEN_ROLE.

Among these tests, `test_admin_cannot_list_classes` and `test_an_admin_cannot_list_or_answer_invitations` are unit tests, because each one only exercises a single route's role check.

These tests are included in the directories `tests/backend/test_teacher_class_listing.py` and `tests/backend/test_class_staff_api.py`.

This PR did not break anything else in the system. Only admins get a different answer, and the existing listing and invitation tests pass unchanged. `tests/backend/test_authorization_table.py` from the #18 branch isn't on main yet, so its rows for these four routes will need to change from `LOGIN` to `PLAYER` when that branch lands.
