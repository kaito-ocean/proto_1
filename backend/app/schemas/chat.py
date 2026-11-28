from datetime import datetime

from pydantic import field_validator, BaseModel, ConfigDict, Field


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    role: str
    content: str
    created_at: datetime

    @field_validator("content")
    @classmethod
    def _hide_note(cls, v: str) -> str:
        from app.ai.agent import strip_note
        return strip_note(v)


class ActionOut(BaseModel):
    id: int
    tool: str
    summary: str
    status: str  # pending | executed | rejected | failed
    destructive: bool
    message_id: int | None
    error: str | None = None


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]
    actions: list[ActionOut] = []


class SendMessage(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)
