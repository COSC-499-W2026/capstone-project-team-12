"""Email verification, the forgot-password request, the password reset, the first password
of a staff account an admin created, and a signed-in user's change of password.

A request for an email that can't be served gets the same answer and does nothing: an unknown
or inactive address, a resend for an address that is already verified or still has a verify
mail waiting, or a reset for one that isn't verified (reset links only go to verified
addresses). The 3-per-hour limit works the same way, by quietly not queueing, since a 429 only
for addresses that exist would give them away. It counts queued mails, the verification email
sent at sign-up included, not requests. Response times still differ a little between real and
unknown addresses. A change of password sends no email and has its own errors.

Nothing here commits; the route does.
"""

from collections.abc import Callable
from datetime import timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.accounts.password import (
    hash_password,
    matched_password_hash,
    validate_password_security,
)
from app.accounts.tokens import create_refresh_token, revoke_refresh_tokens
from app.errors import AppError, ErrorCode
from app.models.accounts import User
from app.models.email import EmailOutbox
from app.models.enums import EmailKind, EmailStatus
from app.services.email import INVALID_LINK, EmailService
from app.services.locks import lock_user

# spec, Rate limits: 3 per hour per address; until requests are counted, queued mails are
MAILS_PER_HOUR = 3
_HOUR = timedelta(hours=1)


def verify_email(token: str, db: Session) -> None:
    """Mark the address verified with a link from the verification email.

    An invalid, used or expired token raises INVALID_TOKEN (400) from consume_token.
    """
    used = EmailService.consume_token(token, EmailKind.VERIFY_EMAIL, db)
    user = db.get_one(User, used.user_id, populate_existing=True)
    if user.email_verified_at is None:
        user.email_verified_at = func.now()
    db.flush()


def reset_password(token: str, new_password: str, db: Session) -> None:
    """Set a new password with a link from the reset email.

    A link for an account that is deactivated or unverified is refused like any bad link (see
    _use_password_link). A reset revokes all the user's refresh tokens, in the same transaction;
    a refused one revokes nothing.
    """
    user = _use_password_link(
        token, new_password, EmailKind.RESET_PASSWORD, lambda u: u.email_verified_at is not None, db
    )
    cancel_waiting_reset_mail(user.id, db)
    # an unused set-password link (3 days) could overwrite the new password
    EmailService.invalidate_user_tokens(user.id, EmailKind.SET_PASSWORD, db)
    # spec: resetting revokes every refresh token, so no device can get a new access token.
    # An access token already issued still works until it expires (60 minutes).
    revoke_refresh_tokens(user.id, db)
    db.flush()


def change_password(user: User, current_password: str, new_password: str, db: Session) -> str:
    """Replace the signed-in user's password and return a new refresh token for this device.

    A wrong current password is INVALID_CREDENTIALS (401); a new one that breaks the rules or is
    the same as the current one is VALIDATION_ERROR (422). An account deactivated during the
    request is ACCOUNT_DISABLED (403). On success, unused reset and set-password links stop working
    and every other refresh token is revoked.
    """
    # the user's own row, not a lookup by email, which an admin may correct meanwhile
    verified = matched_password_hash(user, current_password)
    if verified is None:
        raise AppError(ErrorCode.INVALID_CREDENTIALS)
    validate_password_security(new_password)
    if new_password == current_password:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "The new password must be different from your current password.",
        )
    password_hash = hash_password(new_password)  # slow (bcrypt), so before the lock
    lock_user(user.id, db)  # reloads user; email_tokens are only touched with the user locked
    if not user.is_active:  # deactivated while bcrypt ran, which signed it out everywhere
        raise AppError(ErrorCode.ACCOUNT_DISABLED, "Your account has been disabled.")
    if user.password_hash != verified:  # changed by another request while bcrypt ran unlocked
        raise AppError(ErrorCode.INVALID_CREDENTIALS)
    user.password_hash = password_hash
    # a link sent before this change could otherwise overwrite the new password
    cancel_waiting_reset_mail(user.id, db)
    EmailService.invalidate_user_tokens(user.id, EmailKind.RESET_PASSWORD, db)
    EmailService.invalidate_user_tokens(user.id, EmailKind.SET_PASSWORD, db)
    revoke_refresh_tokens(user.id, db)
    refresh_token, _ = create_refresh_token(user.id, db)
    return refresh_token


def set_password(token: str, new_password: str, db: Session) -> None:
    """Set the first password of a staff account with a link from the set-password email, and
    mark its address verified.

    A link for an account that is deactivated or already has a password is refused like any bad
    link (see _use_password_link). The second case is a set-password email still queued when the
    teacher chose a password: its link must not replace that password.
    """
    user = _use_password_link(
        token, new_password, EmailKind.SET_PASSWORD, lambda u: u.password_hash is None, db
    )
    if user.email_verified_at is None:
        user.email_verified_at = func.now()
    db.flush()


def _use_password_link(
    token: str, new_password: str, kind: EmailKind, can_use: Callable[[User], bool], db: Session
) -> User:
    """Use a reset or set-password link to store the new password, and return its user.

    The password is checked first, so a weak one (422) doesn't use the link up. A bad link, or one
    for an account that is deactivated or that `can_use` refuses, is INVALID_TOKEN (400) and stays
    unused. The link is looked at twice: unlocked before the hash, so unknown tokens don't pay for
    bcrypt, and again when it is consumed, which is the check that counts. `can_use` runs with the
    user locked.
    """
    validate_password_security(new_password)
    # a made-up or stale token is refused before the slow hash, so it costs no CPU
    if not EmailService.is_link_live(token, kind, db):
        raise AppError(ErrorCode.INVALID_TOKEN, INVALID_LINK)
    password_hash = hash_password(new_password)  # slow (bcrypt), so before the user is locked
    with db.begin_nested():  # a refused link is rolled back, so it isn't used up
        used = EmailService.consume_token(token, kind, db)  # locks the user
        user = db.get_one(User, used.user_id, populate_existing=True)
        if not user.is_active or not can_use(user):
            raise AppError(ErrorCode.INVALID_TOKEN, INVALID_LINK)
    user.password_hash = password_hash
    return user


def cancel_waiting_reset_mail(user_id: UUID, db: Session) -> None:
    """Mark the user's pending reset mail FAILED, after their password changed.

    A reset mail still waiting would send another link and keep the one-pending slot taken.
    SKIP LOCKED: the send job locks the row before the user, so waiting here could deadlock.
    The job checks a row it holds itself and doesn't send it (email_sender, #199).
    """
    waiting = select(EmailOutbox.id).where(
        EmailOutbox.user_id == user_id,
        EmailOutbox.template == EmailKind.RESET_PASSWORD,
        EmailOutbox.status == EmailStatus.PENDING,
    )
    stale = EmailOutbox.id.in_(waiting.with_for_update(skip_locked=True))
    db.execute(update(EmailOutbox).where(stale).values(status=EmailStatus.FAILED))


def request_verification_email(email: str, db: Session) -> None:
    """Queue a verification email for an unverified, active account, unless one is waiting."""
    user = _active_user(email, db)
    if user is None or user.email_verified_at is not None:
        return
    pending = select(EmailOutbox.id).where(
        EmailOutbox.user_id == user.id,
        EmailOutbox.template == EmailKind.VERIFY_EMAIL,
        EmailOutbox.status == EmailStatus.PENDING,
        EmailOutbox.to_email == user.email,  # one to an old address will be skipped
    )
    # a pending mail already gets the newest link; the user lock keeps this race-free
    if db.scalar(pending.limit(1)) is None:
        _queue_within_limit(user, EmailKind.VERIFY_EMAIL, db)


def request_password_reset(email: str, db: Session) -> None:
    """Queue a reset email for an active, verified account.

    A pending one is not doubled (queue_email). An unverified user has to verify first.
    """
    user = _active_user(email, db)
    if user is not None and user.email_verified_at is not None:
        _queue_within_limit(user, EmailKind.RESET_PASSWORD, db)


def _active_user(email: str, db: Session) -> User | None:
    """The active account for the address, locked until the route commits.

    The lock makes requests for one address run one at a time, so several sent at once
    can't all count fewer than 3 and each queue a mail. It is FOR NO KEY UPDATE, the lock
    create_token takes, so the outbox insert (which only needs FOR KEY SHARE) isn't blocked.
    """
    address = email.strip().lower()  # stored lowercase
    query = (
        select(User)
        .where(User.email == address)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)  # re-read after waiting for the lock
    )
    user = db.scalars(query).one_or_none()
    return user if user is not None and user.is_active else None


def _queue_within_limit(user: User, kind: EmailKind, db: Session) -> None:
    if EmailService.count_recent(user.email, kind, _HOUR, db) < MAILS_PER_HOUR:
        EmailService.queue_email(user, kind, db)
