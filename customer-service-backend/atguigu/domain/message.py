from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List

"""
通过这种双层 type 的设计，你的系统既保证了底层通信协议的稳定（只有 text 和 object），又保证了上层业务的无限扩展（object 里面可以有无数种自定义的 type）。

"""

class MessageType(str, Enum):
    """
    消息类型:枚举
    """
    TEXT = "text"                       # 普通文本
    OBJECT = "object"                   # 对象


@dataclass(slots=True)
class MessageObject:
    """
    消息对象(业务形态--->两种类型:普通文本、对象)
    """
    type: str                       # 消息类型
    id: str                         # 消息对象id
    title: str = ""                 # 消息标题
    attributes: Dict[str, Any] = field(default_factory=dict)   # 消息属性

    def to_dict(self) -> Dict[str, Any]:
        """
        职责: 将MessageObject转成Dict对象
        :return:
        """
        return {
            "type": self.type,
            "id": self.id,
            "title": self.title,
            "attributes": dict(self.attributes),   # 做一次浅拷贝
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MessageObject":
        """
        职责: 将字典对象转成MessageObject对象
        :param data:
        :return:
        """
        return cls(
            type=data["type"],
            id=data["id"],
            title=data.get("title", ""),
            attributes=dict(data.get("attributes", {})),  # 做一次浅拷贝
        )


@dataclass(slots=True)
class Message:
    message_id: str   # 消息id
    sender_id: str    # 用户id
    type: MessageType # 消息类型   (大分类 text 或 object。它决定了消息的大形态)
    text: str | None = None # 普通文本
    object: MessageObject | None = None # 对象

    def to_dict(self) -> Dict[str, Any]:
        """
        职责：将Message转为字典Dict对象
        :return:
        """
        return {
            "message_id": self.message_id,
            "sender_id": self.sender_id,
            "type": self.type.value,
            "text": self.text,
            "object": self.object.to_dict() if self.object is not None else None,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Message":
        """
        职责: 将字典对象转换为Message对象
        :param data:
        :return:
        """
        # 1. 获取消息对象
        raw_object = data.get("object")

        # 2. 获取消息类型
        msg_type = MessageType(data["type"])

        # 3. 转成消息对象
        return cls(
            message_id=data["message_id"],
            sender_id=data["sender_id"],
            type=MessageType(data["type"]),
            text=data.get("text") if msg_type == MessageType.TEXT else None,
            object=MessageObject.from_dict(raw_object) if raw_object is not None else None
        )


@dataclass(slots=True)                          # 这种设计允许你的机器人从一个简单的聊天窗口，进化为一个能够处理复杂业务流（如下单、查票、选座）的交互式助理。
class BotMessage:
    text: str | None = None                     #  纯文本 (文字负责引导和语气)------------------------说什么
    object: MessageObject | None = None         #  结构化对象 (对象负责展示核心业务数据)---------------是什么 / 怎么用
    suggestions: list[str] | None = None        #  推荐追问 (展示在消息下方的快捷回复chips)

    def to_dict(self) -> Dict[str, Any]:
        """
        职责: 将BotMessage 转成Dict对象
        :return:
        """
        return {
            "text": self.text,
            "object": self.object.to_dict() if self.object is not None else None,
            "suggestions": self.suggestions,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BotMessage":
        """
        职责：将Dict转成BotMessage对象
        :param data:
        :return:
        """

        raw_object = data.get("object")
        return cls(
            text=data.get("text"),
            object=MessageObject.from_dict(raw_object) if raw_object is not None else None,
            suggestions=data.get("suggestions"),
        )


@dataclass(slots=True)
class ProcessResult:
    sender_id: str
    message_id: str
    messages: List[BotMessage] = field(default_factory=list)
