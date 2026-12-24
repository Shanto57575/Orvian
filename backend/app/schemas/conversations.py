"""Response schemas for saved conversations."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.chat import ChatResponse


class ConversationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class SavedMessage(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    # The full answer as it was given (sources, usage, as_of); None for questions.
    response: ChatResponse | None = None
    created_at: datetime


class ConversationDetail(ConversationSummary):
    messages: list[SavedMessage]
