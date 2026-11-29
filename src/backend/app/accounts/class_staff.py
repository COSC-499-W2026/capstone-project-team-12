"""Class staff: the owner and teaching assistants of each class, and the invitations owners send
to make staff and student accounts assistants. The owner also removes assistants and cancels
invitations; the invited user lists their invitations and accepts or declines them. An admin
transfers a class to another teacher.

Classes and enrolments belong to engagement, so they are read and locked only through its
interface. A change for one invitee locks that user first, so it can't interleave with another
change for the same invitee. A change that adds or removes staff then locks the class, as joining
and archiving do, so it can't interleave with archiving the class.

Nothing here commits: the route commits each change, and a refused request rolls back with
nothing written.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.engagement.interface import get_open_class_names, is_actively_enrolled, lock_open_class
from app.errors import AppError, ErrorCode
from app.models.accounts import INVITATION_TTL, ClassStaff, ClassStaffInvitation, User
from app.models.enums import AuditAction, ClassStaffRole, EmailKind, InvitationStatus, UserRole
from app.services import audit
from app.services.email import EmailService
from app.services.locks import lock_user


def class_role(user_id: UUID, class_id: UUID, db: Session) -> str | None:
    """The user's staff role in the class, or None if they aren't staff there."""
    return db.scalar(
        select(ClassStaff.role).where(
            ClassStaff.user_id == user_id, ClassStaff.class_id == class_id
        )
    )


def invite_assistant(
    class_id: UUID,
    inviter_id: UUID,
    email: str,
    db: Session,
) -> ClassStaffInvitation:
    """Invite the staff or student account that uses `email` to assist the class.

    Queues the invitation email. Inviting the same account again while its invitation is
    pending returns that invitation and queues no second email.

    The caller checks that the inviter owns the class and owns the transaction; this
    function never commits.

    Raises:
        NOT_FOUND: Class doesn't exist.
        CLASS_ARCHIVED: Class is archived.
        USER_NOT_FOUND: No staff or student account uses the email.
        FORBIDDEN_ROLE: The email belongs to an admin account.
        VALIDATION_ERROR: The account already owns or assists the class.
        TA_SAME_CLASS_CONFLICT: The account is enrolled in the class as a student.
    """
    invitee = db.scalar(select(User).where(User.email == email.strip().lower()))
    if invitee is None:
        raise AppError(ErrorCode.USER_NOT_FOUND, "No staff or student account uses this email")

    if invitee.role == UserRole.ADMIN:
        raise AppError(ErrorCode.FORBIDDEN_ROLE, "Admin accounts can't assist a class")

    lock_user(invitee.id, db)
    class_name = lock_open_class(class_id, db)

    if class_role(invitee.id, class_id, db) is not None:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "This account is already staff of the class",
            details=[
                {
                    "in": "body",
                    "field": "email",
                    "message": "This account already owns or assists the class",
                }
            ],
        )

    if is_actively_enrolled(invitee.id, class_id, db):
        raise AppError(ErrorCode.TA_SAME_CLASS_CONFLICT)

    open_invitation = _open_invitation(class_id, invitee.id, db)
    if open_invitation is not None:
        return open_invitation

    invitation = ClassStaffInvitation(
        class_id=class_id,
        invitee_id=invitee.id,
        email=invitee.email,
        invited_by=inviter_id,
        # the send-emails job restarts the 7 days when it sends the email
        expires_at=datetime.now(UTC) + INVITATION_TTL,
    )
    db.add(invitation)
    db.flush()

    EmailService.queue_email(
        invitee,
        EmailKind.TA_INVITATION,
        db,
        params={"class_name": class_name, "invitation_id": str(invitation.id)},
    )
    return invitation


def remove_assistant(class_id: UUID, email: str, db: Session) -> bool:
    """Remove the assistant who uses `email` from the class, or cancel their open invitation.

    Return whether anything changed. Repeating the request, or naming the owner or an account
    with no part in the class, changes nothing: the owner is only ever transferred, never
    removed. A cancelled invitation's email, if still queued, is not sent.

    The caller checks that the user owns the class and owns the transaction; this function
    never commits.

    Raises:
        NOT_FOUND: Class doesn't exist.
        CLASS_ARCHIVED: Class is archived.
    """
    user_id = db.scalar(select(User.id).where(User.email == email.strip().lower()))
    if user_id is not None:
        # an accept at the same moment finishes first, so its assistant is removed here too
        lock_user(user_id, db)
    lock_open_class(class_id, db)
    if user_id is None:
        return False

    removed = db.scalars(
        delete(ClassStaff)
        .where(
            ClassStaff.class_id == class_id,
            ClassStaff.user_id == user_id,
            ClassStaff.role == ClassStaffRole.ASSISTANT,
        )
        .returning(ClassStaff.user_id)
    ).all()
    cancelled = db.scalars(
        update(ClassStaffInvitation)
        .where(
            ClassStaffInvitation.class_id == class_id,
            ClassStaffInvitation.invitee_id == user_id,
            ClassStaffInvitation.status == InvitationStatus.PENDING,
        )
        .values(status=InvitationStatus.CANCELLED)
        .returning(ClassStaffInvitation.id)
    ).all()
    return bool(removed or cancelled)


def transfer_class(admin_id: UUID, class_id: UUID, new_owner_id: UUID, db: Session) -> UUID:
    """Make the teacher the owner of the class and return the previous owner's id.

    The previous owner is removed from the class, so they lose access to it; invitations they
    sent stay open. A new owner who assisted the class is promoted, and their pending invitation
    to assist it is cancelled. Recorded in the audit log as transfer_class, with the new owner as
    the target and the previous owner's id in the details.

    Locks the new owner, then the class, as accepting an invitation does, so an accept at the same
    moment either finishes first, and its assistant is promoted, or finds the invitation
    cancelled. The caller checks that the user is an admin and owns the transaction; this
    function never commits.

    Raises:
        USER_NOT_FOUND: No account has new_owner_id.
        FORBIDDEN_ROLE: The account is a student or admin account.
        VALIDATION_ERROR: The account is deactivated, or already owns the class.
        NOT_FOUND: Class doesn't exist.
        CLASS_ARCHIVED: Class is archived.
    """
    new_owner = lock_user(new_owner_id, db)
    if new_owner is None:
        raise AppError(ErrorCode.USER_NOT_FOUND, "No account has this id")
    if new_owner.role != UserRole.STAFF:
        raise AppError(ErrorCode.FORBIDDEN_ROLE, "Only a teacher (staff) account can own a class")
    if not new_owner.is_active:
        raise _new_owner_error("This account is deactivated")
    lock_open_class(class_id, db)
    owner_row = (ClassStaff.class_id == class_id, ClassStaff.role == ClassStaffRole.OWNER)
    previous_owner_id = db.scalars(select(ClassStaff.user_id).where(*owner_row)).one()
    if previous_owner_id == new_owner.id:
        raise _new_owner_error("This account already owns the class")

    # the old row goes first: one owner per class (uq_class_staff_one_owner)
    db.execute(delete(ClassStaff).where(*owner_row))
    db.execute(
        insert(ClassStaff)
        .values(class_id=class_id, user_id=new_owner.id, role=ClassStaffRole.OWNER)
        # an assistant of the class is promoted
        .on_conflict_do_update(
            index_elements=[ClassStaff.class_id, ClassStaff.user_id],
            set_={"role": ClassStaffRole.OWNER},
        )
    )
    db.execute(
        update(ClassStaffInvitation)
        .where(
            ClassStaffInvitation.class_id == class_id,
            ClassStaffInvitation.invitee_id == new_owner.id,
            ClassStaffInvitation.status == InvitationStatus.PENDING,
        )
        .values(status=InvitationStatus.CANCELLED)
    )
    audit.record(
        admin_id,
        AuditAction.TRANSFER_CLASS,
        db,
        target_user_id=new_owner.id,
        target_class_id=class_id,
        details={"previous_owner_id": str(previous_owner_id)},
    )
    db.flush()
    return previous_owner_id


def _new_owner_error(message: str) -> AppError:
    detail = {"in": "body", "field": "new_owner_id", "message": message}
    return AppError(ErrorCode.VALIDATION_ERROR, message, [detail])


def accept_invitation(user_id: UUID, invitation_id: UUID, db: Session) -> UUID:
    """Make the user an assistant of the class they were invited to and return its id.

    TA_SAME_CLASS_CONFLICT is checked again here, since the user may have joined the class as
    a student after being invited; the invitation then stays open. Accepting an invitation
    that was already accepted changes nothing and returns the class's id, even if the class has
    since been archived, so a retry succeeds but can't re-add an assistant the owner has since
    removed.

    Locks the user, then the class, as joining a class does, so a join and an accept at the
    same moment can't both pass their check. The caller checks that the user is signed in and
    owns the transaction; this function never commits.

    Raises:
        NOT_FOUND: No such invitation for this user, or it was declined, cancelled or has
            expired.
        CLASS_ARCHIVED: Class is archived.
        TA_SAME_CLASS_CONFLICT: The user is enrolled in the class as a student.
    """
    lock_user(user_id, db)
    invitation = _users_invitation(user_id, invitation_id, db)

    class_id = invitation.class_id
    if invitation.status == InvitationStatus.ACCEPTED:
        return class_id

    lock_open_class(class_id, db)

    now = datetime.now(UTC)
    if not _is_open(invitation, now):
        raise AppError(ErrorCode.NOT_FOUND, _NOT_FOUND)

    if is_actively_enrolled(user_id, class_id, db):
        raise AppError(ErrorCode.TA_SAME_CLASS_CONFLICT)

    invitation.status = InvitationStatus.ACCEPTED
    invitation.responded_at = now
    # an admin may have transferred the class to the user meanwhile; they stay its owner
    db.execute(
        insert(ClassStaff)
        .values(class_id=class_id, user_id=user_id, role=ClassStaffRole.ASSISTANT)
        .on_conflict_do_nothing()
    )
    db.flush()
    return class_id


def decline_invitation(user_id: UUID, invitation_id: UUID, db: Session) -> UUID:
    """Decline the user's invitation to assist a class and return the class's id.

    Declining an invitation that was already declined changes nothing. Declining doesn't
    change the class, so an invitation to an archived class can be declined too.

    Locks the user first, as accepting does, so an accept and a decline of the same invitation
    can't both pass. The caller checks that the user is signed in and owns the transaction;
    this function never commits.

    Raises:
        NOT_FOUND: No such invitation for this user, or it was accepted, cancelled or has
            expired.
    """
    lock_user(user_id, db)
    invitation = _users_invitation(user_id, invitation_id, db)

    if invitation.status == InvitationStatus.DECLINED:
        return invitation.class_id

    now = datetime.now(UTC)
    if not _is_open(invitation, now):
        raise AppError(ErrorCode.NOT_FOUND, _NOT_FOUND)

    invitation.status = InvitationStatus.DECLINED
    invitation.responded_at = now
    db.flush()
    return invitation.class_id


@dataclass(frozen=True)
class PendingInvitation:
    """An invitation to assist a class that the user can still answer."""

    id: UUID
    class_id: UUID
    class_name: str
    expires_at: datetime


def list_invitations(user_id: UUID, db: Session) -> list[PendingInvitation]:
    """Return the invitations the user can still answer, newest first.

    Expired invitations and invitations to archived classes are left out, since they can no
    longer be accepted. This operation is read-only and does not commit or flush.
    """
    invitations = db.scalars(
        select(ClassStaffInvitation)
        .where(
            ClassStaffInvitation.invitee_id == user_id,
            ClassStaffInvitation.status == InvitationStatus.PENDING,
            ClassStaffInvitation.expires_at > datetime.now(UTC),
        )
        .order_by(ClassStaffInvitation.created_at.desc(), ClassStaffInvitation.id)
    ).all()
    class_names = get_open_class_names({invitation.class_id for invitation in invitations}, db)
    return [
        PendingInvitation(
            invitation.id,
            invitation.class_id,
            class_names[invitation.class_id],
            invitation.expires_at,
        )
        for invitation in invitations
        if invitation.class_id in class_names
    ]


_NOT_FOUND = "Invitation not found"


def _users_invitation(user_id: UUID, invitation_id: UUID, db: Session) -> ClassStaffInvitation:
    """The user's invitation, read again under the user's lock so an owner's cancel that
    committed meanwhile is seen."""
    invitation = db.scalar(
        select(ClassStaffInvitation)
        .where(
            ClassStaffInvitation.id == invitation_id,
            ClassStaffInvitation.invitee_id == user_id,
        )
        .execution_options(populate_existing=True)
    )
    if invitation is None:
        raise AppError(ErrorCode.NOT_FOUND, _NOT_FOUND)
    return invitation


def _is_open(invitation: ClassStaffInvitation, now: datetime) -> bool:
    """Whether the invitee can still answer the invitation."""
    return invitation.status == InvitationStatus.PENDING and invitation.expires_at > now


def _open_invitation(class_id: UUID, invitee_id: UUID, db: Session) -> ClassStaffInvitation | None:
    """The account's pending invitation to the class, if any."""
    return db.scalar(
        select(ClassStaffInvitation)
        .where(
            ClassStaffInvitation.class_id == class_id,
            ClassStaffInvitation.invitee_id == invitee_id,
            ClassStaffInvitation.status == InvitationStatus.PENDING,
        )
        .execution_options(populate_existing=True)
    )
