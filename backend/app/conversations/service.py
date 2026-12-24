"""Saved conversations, visible only to the person who had them.

Every query filters by user and account. The demo user is shared by many visitors, so demo
conversations are also tied to the sign-in session that created them: a visitor sees only
their own, and they are deleted once that session has expired.
"""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, and_, delete, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.demo import is_demo_user
from app.db.models import Conversation, ConversationMessage, User, UserSession
from app.schemas.chat import ChatResponse

logger = logging.getLogger(__name__)

MAX_CONVERSATIONS_PER_OWNER = 100
MAX_MESSAGES_RETURNED = 200
TITLE_CHARS = 80


def _title(question: str) -> str:
    line = " ".join(question.split())
    return line if len(line) <= TITLE_CHARS else f"{line[: TITLE_CHARS - 1].rstrip()}…"


class ConversationService:
    def __init__(self, db: AsyncSession, user_session: UserSession) -> None:
        self._db = db
        self._session_id = user_session.id
        self._user: User = user_session.user

    def _owned(self) -> ColumnElement[bool]:
        return and_(
            Conversation.user_id == self._user.id,
            Conversation.account_id == self._user.account_id,
            or_(
                Conversation.session_id.is_(None),
                Conversation.session_id == self._session_id,
            ),
        )

    async def list_recent(self) -> list[Conversation]:
        rows = await self._db.execute(
            select(Conversation)
            .where(self._owned())
            .order_by(Conversation.updated_at.desc(), Conversation.id)
            .limit(MAX_CONVERSATIONS_PER_OWNER)
        )
        return list(rows.scalars())

    async def get(self, conversation_id: uuid.UUID) -> Conversation | None:
        return (
            await self._db.execute(
                select(Conversation).where(Conversation.id == conversation_id, self._owned())
            )
        ).scalar_one_or_none()

    async def messages(self, conversation: Conversation) -> list[ConversationMessage]:
        """The latest messages, oldest first."""
        rows = await self._db.execute(
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conversation.id)
            .order_by(ConversationMessage.position.desc())
            .limit(MAX_MESSAGES_RETURNED)
        )
        return list(rows.scalars())[::-1]

    async def delete(self, conversation_id: uuid.UUID) -> bool:
        conversation = await self.get(conversation_id)
        if conversation is None:
            return False
        await self._delete_ids([conversation.id])
        await self._db.commit()
        return True

    async def record_turn(
        self, conversation_id: uuid.UUID | None, question: str, response: ChatResponse
    ) -> uuid.UUID | None:
        """Save one question and its answer; returns the conversation it was saved in.

        An unknown ID (deleted in another tab, or someone else's) starts a new conversation.
        Failing to save never costs the user their answer: it is logged and None is returned.
        """
        if self._user.account_id is None:
            return None
        try:
            return await self._record_turn(conversation_id, question, response)
        except SQLAlchemyError as exc:
            await self._db.rollback()
            logger.error(
                "conversation.save_failed error_type=%s",
                type(exc).__name__,
                extra={"correlation_id": response.correlation_id},
            )
            return None

    async def _record_turn(
        self, conversation_id: uuid.UUID | None, question: str, response: ChatResponse
    ) -> uuid.UUID:
        now = datetime.now(UTC)
        conversation: Conversation | None = None
        if conversation_id is not None:
            # Locked so two tabs answering at once cannot take the same position.
            conversation = (
                await self._db.execute(
                    select(Conversation)
                    .where(Conversation.id == conversation_id, self._owned())
                    .with_for_update()
                )
            ).scalar_one_or_none()
        if conversation is None:
            await self._prune()
            conversation = Conversation(
                id=uuid.uuid4(),
                account_id=self._user.account_id,
                user_id=self._user.id,
                session_id=self._session_id if is_demo_user(self._user) else None,
                title=_title(question),
                created_at=now,
                updated_at=now,
            )
            self._db.add(conversation)
            await self._db.flush()
        last = (
            await self._db.execute(
                select(func.max(ConversationMessage.position)).where(
                    ConversationMessage.conversation_id == conversation.id
                )
            )
        ).scalar_one_or_none()
        position = 0 if last is None else last + 1
        conversation.updated_at = now
        self._db.add_all(
            [
                ConversationMessage(
                    conversation_id=conversation.id,
                    position=position,
                    role="user",
                    content=question,
                    created_at=now,
                ),
                ConversationMessage(
                    conversation_id=conversation.id,
                    position=position + 1,
                    role="assistant",
                    content=response.answer,
                    response=response.model_dump(mode="json", exclude={"conversation_id"}),
                    created_at=now,
                ),
            ]
        )
        await self._db.commit()
        return conversation.id

    async def _prune(self) -> None:
        """Make room for a new conversation and drop chats of expired demo sessions."""
        oldest = await self._db.execute(
            select(Conversation.id)
            .where(self._owned())
            .order_by(Conversation.updated_at.desc(), Conversation.id)
            .offset(MAX_CONVERSATIONS_PER_OWNER - 1)
        )
        await self._delete_ids(list(oldest.scalars()))
        if is_demo_user(self._user):
            expired = await self._db.execute(
                select(Conversation.id)
                .join(UserSession, UserSession.id == Conversation.session_id)
                .where(
                    Conversation.user_id == self._user.id,
                    UserSession.expires_at < datetime.now(UTC),
                )
            )
            await self._delete_ids(list(expired.scalars()))

    async def _delete_ids(self, ids: list[uuid.UUID]) -> None:
        if not ids:
            return
        await self._db.execute(
            delete(ConversationMessage).where(ConversationMessage.conversation_id.in_(ids))
        )
        await self._db.execute(delete(Conversation).where(Conversation.id.in_(ids)))
