from typing import Any

from langchain_core.output_parsers import StrOutputParser

from atguigu.domain.message import BotMessage, Message
from atguigu.domain.state import DialogueState
from atguigu.prompts import load_prompt_template
from atguigu.prompts.transcript import TranscriptBuilder


class ClarifyResponder:
    """Render validator-driven clarify replies in a more natural tone."""

    def __init__(
        self,
        llm: Any | None = None,
        transcript_builder: TranscriptBuilder | None = None,
        output_parser: StrOutputParser | None = None,
    ) -> None:
        self.llm = llm
        self.transcript_builder = transcript_builder or TranscriptBuilder()
        self.output_parser = output_parser or StrOutputParser()
        self.prompt = load_prompt_template("clarify/rewrite")

    async def respond(
        self,
        message: Message,
        state: DialogueState,
        reason: str | None,
        clarify_target: str | None,
        fallback_message: str | None,
    ) -> list[BotMessage]:
        fallback = (fallback_message or "").strip()
        if not fallback:
            return []

        if self.llm is None:
            return [BotMessage(text=fallback)]

        transcript = self.transcript_builder.build_transcript(
            state.current_session_turns()
        )
        transcript = self.transcript_builder.append_user_message(transcript, message)
        focused_object = state.focused_object
        focused_object_text = None
        if focused_object is not None:
            focused_object_text = (
                f"type={focused_object.type}, id={focused_object.id}, title={focused_object.title}"
            )

        chain = self.prompt | self.llm | self.output_parser
        rewritten = (
            await chain.ainvoke(
                {
                    "reason": reason or "",
                    "clarify_target": clarify_target or "",
                    "fallback_message": fallback,
                    "focused_object": focused_object_text,
                    "history": transcript,
                    "user_message": message.text or "",
                }
            )
        ).strip()
        return [BotMessage(text=rewritten or fallback)]


def build_clarify_message(
    *,
    reason: str | None,
    state: Any,
) -> str:
    if reason == "multiple_tracks":
        return "你这次同时提到了多个方向。我们先处理一个，你想先办业务还是先咨询信息呢？"

    if reason in ("missing_task_commands", "invalid_task_commands", "multiple_task_flows", "unknown_task_flow"):
        return "你这次是想办理什么业务呢？比如查订单、查物流，或者申请退款。"

    focused_object = getattr(state, "focused_object", None)
    if reason == "missing_focused_object":
        if focused_object is not None and focused_object.type == "order":
            return "请先发送你想咨询的订单，我再继续帮你看。"
        return "请先发送你想咨询的商品或订单，我再继续帮你看。"

    if reason in ("missing_knowledge_intent", "unknown_knowledge_intent"):
        return "你是想了解商品信息、订单信息，还是售后配送规则呢？"

    if reason == "missing_track":
        return "你是想先处理业务问题，还是先咨询信息呢？"

    return "我还需要再确认一下你的意思，你可以换个更具体的说法告诉我。"
