from pydantic import BaseModel, model_serializer


class ChatObjectPayload(BaseModel):
    type: str   # 对象类型
    id: str     # 对象ID
    title: str | None = None    # 对象描述
    attributes: dict = {}       # 对象属性


class ChatRequest(BaseModel):
    sender_id: str
    text: str | None = None
    object: ChatObjectPayload | None = None
    message_id: str | None = None


class BotMessageResponse(BaseModel):
    text: str | None = None
    object: ChatObjectPayload | None = None
    suggestions: list[str] | None = None


class ChatResponse(BaseModel):
    sender_id: str
    message_id: str
    messages: list[BotMessageResponse]


class ChatHistoryMessageResponse(BaseModel):
    role: str
    text: str | None = None
    object: ChatObjectPayload | None = None


class ChatHistoryResponse(BaseModel):
    sender_id: str
    messages: list[ChatHistoryMessageResponse]


class TtsRequest(BaseModel):
    text: str
