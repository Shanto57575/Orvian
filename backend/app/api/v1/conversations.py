"""List, reopen and delete the signed-in person's saved conversations."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_session, require_verified_user, validate_csrf
from app.conversations.service import ConversationService
from app.db.models import ConversationMessage, UserSession
from app.db.session import get_db_session
from app.schemas.conversations import ConversationDetail, ConversationSummary, SavedMessage

router = APIRouter(dependencies=[Depends(require_verified_user)])

_NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")


def get_conversation_service(
    db: AsyncSession = Depends(get_db_session),
    user_session: UserSession = Depends(get_current_session),
) -> ConversationService:
    return ConversationService(db, user_session)


def _saved_message(row: ConversationMessage) -> SavedMessage:
    try:
        return SavedMessage.model_validate(row)
    except ValidationError:
        # Saved by an older version whose answer format has since changed: keep the text.
        return SavedMessage.model_validate(
            {"id": row.id, "role": row.role, "content": row.content, "created_at": row.created_at}
        )


@router.get("", response_model=list[ConversationSummary])
async def list_conversations(
    service: ConversationService = Depends(get_conversation_service),
) -> list[ConversationSummary]:
    """Saved conversations, most recently used first."""
    return [ConversationSummary.model_validate(c) for c in await service.list_recent()]


@router.get("/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: uuid.UUID,
    service: ConversationService = Depends(get_conversation_service),
) -> ConversationDetail:
    """One conversation with its messages. 404 for one that is not the caller's."""
    conversation = await service.get(conversation_id)
    if conversation is None:
        raise _NOT_FOUND
    messages = await service.messages(conversation)
    return ConversationDetail(
        **ConversationSummary.model_validate(conversation).model_dump(),
        messages=[_saved_message(m) for m in messages],
    )


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(validate_csrf)],
)
async def delete_conversation(
    conversation_id: uuid.UUID,
    service: ConversationService = Depends(get_conversation_service),
) -> None:
    """Permanently delete one conversation."""
    if not await service.delete(conversation_id):
        raise _NOT_FOUND
