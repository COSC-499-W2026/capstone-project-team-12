"""Accounts as admins manage them through the admin API: creating, listing, deactivating and
reactivating staff (teacher) accounts, changing their content rights, and looking up any account
to correct its email or send it a reset link.

To create one, the admin gives the address, the username and whether the teacher has content
rights; the teacher then chooses a password from the emailed set-password link (valid 3 days),
so the account has no password until then. The list holds staff and admin accounts and the
lookup accounts of any role, but neither finds deleted ones. Only staff accounts can be
deactivated or reactivated, or have content rights; admin accounts can't be changed here at all.

Nothing here commits: the route commits each change and its audit entry together, and a
refused request rolls back with nothing written. Reading the list writes nothing.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session

from app.accounts.register import (
    DELETED_EMAIL_DOMAIN,
    insert_user,
    refuse_taken_email,
    stored_email,
    taken_as_409,
)
from app.accounts.tokens import revoke_refresh_tokens
from app.errors import AppError, ErrorCode
from app.models.accounts import User
from app.models.email import TOKEN_KINDS
from app.models.enums import AuditAction, EmailKind, UserRole
from app.services import audit
from app.services.email import EmailService
from app.services.locks import lock_user

USER_NOT_FOUND_MESSAGE = "No account has this id."
DELETED_MESSAGE = "This account was deleted."
ONLY_STAFF_MESSAGE = "Only staff accounts can be deactivated or reactivated."
ADMIN_ACCOUNT_MESSAGE = "Admin accounts can't be changed through the admin API."
CONTENT_RIGHTS_MESSAGE = "Only staff accounts have content rights."


def deleted_email(user_id: UUID) -> str:
    """The address a deleted (anonymised) account gets. Nothing can be sent to the reserved
    .invalid domain, and email_is_valid refuses this domain wherever an address is entered, so
    only a deletion gives an account this address."""
    return f"deleted-{user_id.hex}@{DELETED_EMAIL_DOMAIN}"


def is_deleted(user: User) -> bool:
    """Whether the account was deleted, which can't be undone or repeated."""
    return user.email == deleted_email(user.id)


def lock_account(user_id: UUID, db: Session) -> User:
    """Lock the account an admin changes (lock_user) and return it.

    404 USER_NOT_FOUND for an unknown or deleted account: changing a deleted one would undo part
    of the deletion.
    """
    user = lock_user(user_id, db)
    if user is None:
        raise AppError(ErrorCode.USER_NOT_FOUND, USER_NOT_FOUND_MESSAGE)
    if is_deleted(user):
        raise AppError(ErrorCode.USER_NOT_FOUND, DELETED_MESSAGE)
    return user


def create_teacher(
    admin_id: UUID, email: str, username: str, can_manage_content: bool, db: Session
) -> User:
    """Add an active staff account with no password, queue its set-password email and record
    create_staff in the audit log with the new account as the target.

    The address is stored lowercase. 422 VALIDATION_ERROR if the address or the username is
    badly formed; 409 EMAIL_TAKEN or USERNAME_TAKEN if another account has either one.
    """
    # no password: the teacher sets it from the emailed link
    user = insert_user(
        email, username, None, role=UserRole.STAFF, can_manage_content=can_manage_content, db=db
    )
    EmailService.queue_email(user, EmailKind.SET_PASSWORD, db)  # the token is made when sent
    # the account itself holds the address and username, so the entry only adds the rights
    # it started with
    audit.record(
        admin_id,
        AuditAction.CREATE_STAFF,
        db,
        target_user_id=user.id,
        details={"can_manage_content": can_manage_content},
    )
    return user


@dataclass(frozen=True)
class AccountPage:
    items: tuple[User, ...]
    total: int  # matching accounts on every page


LISTED_ROLES = (UserRole.STAFF, UserRole.ADMIN)


def list_staff_accounts(
    offset: int, limit: int, db: Session, *, email: str | None = None
) -> AccountPage:
    """Up to `limit` staff and admin accounts after the first `offset`, deactivated ones too,
    so they can be reactivated. Students and deleted accounts are never listed.

    `email` keeps only the addresses that contain it, in any case; `%` and `_` in it match
    themselves. Ordered by username in any case (the order of uq_users_username_lower), then
    by id, so pages don't overlap. An offset past the end gives no items.
    """
    matching: list[ColumnElement[bool]] = [User.role.in_(LISTED_ROLES)]
    if email is not None:
        # addresses are stored lowercase
        matching.append(User.email.contains(_search_term(email), autoescape=True))
    return _page(matching, offset, limit, db)


def find_accounts(query: str, offset: int, limit: int, db: Session) -> AccountPage:
    """Up to `limit` accounts of any role after the first `offset` whose address or username
    contains `query`, in any case, deactivated ones too. Searched and ordered as
    list_staff_accounts, and deleted accounts are left out as there: their usernames all start
    with deleted-user-, so searching for "deleted" would list every one."""
    term = _search_term(query)
    username = func.lower(User.username)
    matching = [
        or_(User.email.contains(term, autoescape=True), username.contains(term, autoescape=True))
    ]
    return _page(matching, offset, limit, db)


def _search_term(text: str) -> str:
    """The text to search for: trimmed and lowercase. The routes refuse a blank one, which would
    match every account."""
    return text.strip().lower()


def _page(matching: list[ColumnElement[bool]], offset: int, limit: int, db: Session) -> AccountPage:
    """The page of accounts that match, leaving out deleted ones."""
    # only a deletion gives an account this domain (deleted_email)
    where = [*matching, ~User.email.endswith(f"@{DELETED_EMAIL_DOMAIN}", autoescape=True)]
    total = db.scalar(select(func.count()).select_from(User).where(*where)) or 0
    if offset >= total:
        return AccountPage(items=(), total=total)
    users = db.scalars(
        select(User)
        .where(*where)
        .order_by(func.lower(User.username), User.id)
        .offset(offset)
        .limit(limit)
    )
    return AccountPage(items=tuple(users), total=total)


def set_staff_active(admin_id: UUID, user_id: UUID, active: bool, db: Session) -> User:
    """Deactivate (active=False) or reactivate a staff account and record deactivate or
    reactivate in the audit log with the account as the target. Repeating either is allowed
    and recorded again.

    Deactivating also revokes every refresh token, so the account is signed out everywhere: it
    can't sign in or refresh, and get_current_user refuses its access tokens. The tokens stay
    revoked when it is reactivated. Content rights and classes are kept.

    The user is locked FOR NO KEY UPDATE first, as a password reset does. A login or refresh
    holds FOR SHARE on it while adding a token, so one in progress commits first and its token
    is revoked too; a later one sees the account is deactivated.

    404 USER_NOT_FOUND for an unknown or deleted account, 403 FORBIDDEN_ROLE for an admin or
    student account; either records nothing, since nothing changed.
    """
    user = lock_account(user_id, db)
    if user.role != UserRole.STAFF:
        # admin accounts are managed with the command-line tool; students are not staff
        raise AppError(ErrorCode.FORBIDDEN_ROLE, ONLY_STAFF_MESSAGE)
    was_active = user.is_active
    user.is_active = active
    db.flush()
    if not active:
        revoke_refresh_tokens(user.id, db)
    # only whether it changed: an address or username here would outlive the account being
    # anonymised
    audit.record(
        admin_id,
        AuditAction.REACTIVATE if active else AuditAction.DEACTIVATE,
        db,
        target_user_id=user.id,
        details={"was_active": was_active},
    )
    return user


def update_user(
    admin_id: UUID,
    user_id: UUID,
    db: Session,
    *,
    email: str | None = None,
    can_manage_content: bool | None = None,
) -> User:
    """Correct the account's email, change its content rights, or both, and record each change in
    the audit log (change_email, change_content_rights) with the account as the target. None
    leaves a field as it is. Repeating a change is allowed and recorded again.

    The address is stored lowercase and counts as verified, since the admin has checked who the
    user is (spec, Forgotten password); links already sent to the old address stop working.
    Content rights take effect on the account's next request, as get_current_user reads them.

    404 USER_NOT_FOUND for an unknown or deleted account; 403 FORBIDDEN_ROLE for an admin account,
    or for content rights on a student account; 422 VALIDATION_ERROR for a badly formed address;
    409 EMAIL_TAKEN if another account has it. Every check comes before the first write, so a
    refused request changes and records nothing.
    """
    user = lock_account(user_id, db)
    if user.role == UserRole.ADMIN:
        # admin accounts are managed with the command-line tool
        raise AppError(ErrorCode.FORBIDDEN_ROLE, ADMIN_ACCOUNT_MESSAGE)
    if can_manage_content is not None and user.role != UserRole.STAFF:
        raise AppError(ErrorCode.FORBIDDEN_ROLE, CONTENT_RIGHTS_MESSAGE)
    if email is not None:
        _correct_email(admin_id, user, email, db)
    if can_manage_content is not None:
        had_content_rights = user.can_manage_content
        user.can_manage_content = can_manage_content
        audit.record(
            admin_id,
            AuditAction.CHANGE_CONTENT_RIGHTS,
            db,
            target_user_id=user.id,
            details={
                "can_manage_content": can_manage_content,
                "had_content_rights": had_content_rights,
            },
        )
    db.flush()
    return user


def _correct_email(admin_id: UUID, user: User, email: str, db: Session) -> None:
    address, details = stored_email(email)
    if details:
        raise AppError(ErrorCode.VALIDATION_ERROR, details[0]["message"], details)
    was_verified = user.email_verified_at is not None
    address_changed = address != user.email
    if address_changed:
        refuse_taken_email(address, db)
        user.email = address
        with taken_as_409():  # another request may take the address after the check above
            db.flush()
        # the old address may be someone else's, so links sent there stop working
        for kind in TOKEN_KINDS:
            EmailService.invalidate_user_tokens(user.id, kind, db)
    if address_changed or not was_verified:
        user.email_verified_at = func.now()
    # whether it changed, not the addresses: they would outlive the account being anonymised
    audit.record(
        admin_id,
        AuditAction.CHANGE_EMAIL,
        db,
        target_user_id=user.id,
        details={"address_changed": address_changed, "was_verified": was_verified},
    )


def send_reset_link(admin_id: UUID, user_id: UUID, db: Session) -> EmailKind:
    """Queue a one-time password reset email to the account's current address, or a new
    set-password email if it has never had a password, and return which. Recorded in the audit
    log as send_reset_link, with the account as the target and the email's kind in the details.

    A reset email adds nothing while one is still waiting (queue_email); either link is created
    when its email is sent, and only the newest of a kind works.

    404 USER_NOT_FOUND for an unknown or deleted account; 403 FORBIDDEN_ROLE for an admin account;
    422 VALIDATION_ERROR for a deactivated account, or one with a password and an unverified
    address: reset links only go to verified addresses, so correcting the address (update_user)
    comes first. The link would be refused in either case. A refused request queues and records
    nothing.
    """
    user = lock_account(user_id, db)
    if user.role == UserRole.ADMIN:
        raise AppError(ErrorCode.FORBIDDEN_ROLE, ADMIN_ACCOUNT_MESSAGE)
    if not user.is_active:
        raise _link_refused("This account is deactivated.")
    if user.password_hash is None:
        kind = EmailKind.SET_PASSWORD
    elif user.email_verified_at is None:
        raise _link_refused("The address isn't verified. Correct it first, which verifies it.")
    else:
        kind = EmailKind.RESET_PASSWORD
    EmailService.queue_email(user, kind, db)
    audit.record(
        admin_id, AuditAction.SEND_RESET_LINK, db, target_user_id=user.id, details={"sent": kind}
    )
    db.flush()
    return kind


def _link_refused(message: str) -> AppError:
    detail = {"in": "path", "field": "user_id", "message": message}
    return AppError(ErrorCode.VALIDATION_ERROR, message, [detail])
