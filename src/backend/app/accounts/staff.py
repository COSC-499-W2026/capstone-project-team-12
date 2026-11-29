"""Accounts as admins manage them through the admin API: creating, listing, deactivating and
reactivating staff (teacher) accounts, changing their content rights, and correcting the email
of a staff or student account.

To create one, the admin gives the address, the username and whether the teacher has content
rights; the teacher then chooses a password from the emailed set-password link (valid 3 days),
so the account has no password until then. The list holds staff and admin accounts, but not
deleted ones. Only staff accounts can be deactivated or reactivated, or have content rights;
admin accounts can't be changed here at all.

Nothing here commits: the route commits each change and its audit entry together, and a
refused request rolls back with nothing written. Reading the list writes nothing.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.accounts.register import (
    DELETED_EMAIL_DOMAIN,
    EMAIL_TAKEN_MESSAGE,
    INVALID_EMAIL_MESSAGE,
    email_exists,
    email_is_valid,
    insert_user,
)
from app.accounts.tokens import revoke_refresh_tokens
from app.db import violated_constraint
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
class StaffPage:
    items: tuple[User, ...]
    total: int  # matching accounts on every page


LISTED_ROLES = (UserRole.STAFF, UserRole.ADMIN)


def list_staff_accounts(
    offset: int, limit: int, db: Session, *, email: str | None = None
) -> StaffPage:
    """Up to `limit` staff and admin accounts after the first `offset`, deactivated ones too,
    so they can be reactivated. Students and deleted accounts are never listed.

    `email` keeps only the addresses that contain it, in any case; `%` and `_` in it match
    themselves. Ordered by username in any case (the order of uq_users_username_lower), then
    by id, so pages don't overlap. An offset past the end gives no items.
    """
    matching: list[ColumnElement[bool]] = [
        User.role.in_(LISTED_ROLES),
        # only a deletion gives an account this domain (deleted_email)
        ~User.email.endswith(f"@{DELETED_EMAIL_DOMAIN}", autoescape=True),
    ]
    if email is not None:
        # addresses are stored lowercase
        matching.append(User.email.contains(email.strip().lower(), autoescape=True))
    total = db.scalar(select(func.count()).select_from(User).where(*matching)) or 0
    if offset >= total:
        return StaffPage(items=(), total=total)
    users = db.scalars(
        select(User)
        .where(*matching)
        .order_by(func.lower(User.username), User.id)
        .offset(offset)
        .limit(limit)
    )
    return StaffPage(items=tuple(users), total=total)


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
    user = lock_user(user_id, db)
    if user is None:
        raise AppError(ErrorCode.USER_NOT_FOUND, USER_NOT_FOUND_MESSAGE)
    # reactivating a deleted account would undo part of the deletion
    if is_deleted(user):
        raise AppError(ErrorCode.USER_NOT_FOUND, DELETED_MESSAGE)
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

    404 USER_NOT_FOUND for an unknown id; 403 FORBIDDEN_ROLE for an admin account, or for content
    rights on a student account; 422 VALIDATION_ERROR for a badly formed address; 409 EMAIL_TAKEN
    if another account has it. Every check comes before the first write, so a refused request
    changes and records nothing.
    """
    user = lock_user(user_id, db)
    if user is None:
        raise AppError(ErrorCode.USER_NOT_FOUND, USER_NOT_FOUND_MESSAGE)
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
    address = email.strip().lower()
    if not email_is_valid(address):
        detail = {"in": "body", "field": "email", "message": INVALID_EMAIL_MESSAGE}
        raise AppError(ErrorCode.VALIDATION_ERROR, INVALID_EMAIL_MESSAGE, [detail])
    was_verified = user.email_verified_at is not None
    address_changed = address != user.email
    if address_changed:
        if email_exists(address, db):
            raise AppError(ErrorCode.EMAIL_TAKEN, EMAIL_TAKEN_MESSAGE)
        user.email = address
        try:
            db.flush()
        except IntegrityError as err:
            # another request took the address after the check above
            if violated_constraint(err) == "uq_users_email":
                raise AppError(ErrorCode.EMAIL_TAKEN, EMAIL_TAKEN_MESSAGE) from err
            raise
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
