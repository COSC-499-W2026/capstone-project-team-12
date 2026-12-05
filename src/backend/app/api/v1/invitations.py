"""The signed-in user's invitations to assist a class. Its own module, so me.py doesn't grow."""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.accounts.interface import (
    accept_invitation,
    decline_invitation,
    list_invitations,
    require_player,
)
from app.db import get_db
from app.errors import error_responses
from app.models.accounts import User
from app.models.enums import InvitationStatus

invitations_router = APIRouter(prefix="/me/invitations", tags=["me"])


class InvitationItem(BaseModel):
    """An invitation to assist a class that the user can still answer."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    class_id: UUID
    class_name: str
    expires_at: datetime


class InvitationAnswerResponse(BaseModel):
    """The class an invitation was for and the user's answer to it."""

    class_id: UUID
    status: InvitationStatus


@invitations_router.get(
    "",
    response_model=list[InvitationItem],
    operation_id="listMyInvitations",
    summary="List my invitations to assist a class",
    description=(
        "Return the teaching assistant invitations the signed-in user can still answer, newest "
        "first. Expired invitations and invitations to archived classes are left out. Staff and "
        "student accounts can be invited; admin accounts never are, so for them it is 403 "
        "FORBIDDEN_ROLE."
    ),
    responses=error_responses(HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN),
)
def list_my_invitations(
    user: Annotated[User, Depends(require_player)], db: Annotated[Session, Depends(get_db)]
) -> list[InvitationItem]:
    """List the user's open invitations without modifying them."""
    return [InvitationItem.model_validate(item) for item in list_invitations(user.id, db)]


@invitations_router.post(
    "/{invitation_id}/accept",
    response_model=InvitationAnswerResponse,
    operation_id="acceptInvitation",
    summary="Accept an invitation to assist a class",
    description=(
        "Make the signed-in user a teaching assistant of the class; the account's role does not "
        "change. A student enrolled in the class gets 409 TA_SAME_CLASS_CONFLICT, checked again "
        "here because they may have joined after being invited; the invitation stays open. An "
        "archived class gets 409 CLASS_ARCHIVED. Another user's invitation, or one that was "
        "declined, cancelled or has expired, gets 404 NOT_FOUND. Accepting again returns 200 "
        "and changes nothing, even if the class has been archived since. Admins get 403 "
        "FORBIDDEN_ROLE."
    ),
    responses=error_responses(
        HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT
    ),
)
def accept_my_invitation(
    invitation_id: UUID,
    user: Annotated[User, Depends(require_player)],
    db: Annotated[Session, Depends(get_db)],
) -> InvitationAnswerResponse:
    """Accept the invitation in one transaction."""
    class_id = accept_invitation(user.id, invitation_id, db)
    db.commit()
    return InvitationAnswerResponse(class_id=class_id, status=InvitationStatus.ACCEPTED)


@invitations_router.post(
    "/{invitation_id}/decline",
    response_model=InvitationAnswerResponse,
    operation_id="declineInvitation",
    summary="Decline an invitation to assist a class",
    description=(
        "Decline the signed-in user's invitation, including one to a class that has since been "
        "archived. Another user's invitation, or one that was accepted, cancelled or has "
        "expired, gets 404 NOT_FOUND. Declining again returns 200 and changes nothing. Admins "
        "get 403 FORBIDDEN_ROLE."
    ),
    responses=error_responses(HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND),
)
def decline_my_invitation(
    invitation_id: UUID,
    user: Annotated[User, Depends(require_player)],
    db: Annotated[Session, Depends(get_db)],
) -> InvitationAnswerResponse:
    """Decline the invitation in one transaction."""
    class_id = decline_invitation(user.id, invitation_id, db)
    db.commit()
    return InvitationAnswerResponse(class_id=class_id, status=InvitationStatus.DECLINED)
