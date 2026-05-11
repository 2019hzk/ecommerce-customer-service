from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, List, Optional, Any

from atguigu.task.flow.links import (
    FlowStepLink,
    link_from_json,
)


class FlowStepType(str, Enum):
    START = "start"  # 流程开始                 (业务流程以及系统流程都能映射)
    ACTION = "action"  # 执行动作               (业务流程以及系统流程都能映射)
    COLLECT = "collect"  # 收集槽位信息          (业务流程映射)
    SET_SLOTS = "set_slots"  # 设置槽位值        (暂无映射)
    END = "end"  # 流程结束                      (业务流程以及系统流程都能映射)


@dataclass(slots=True)
class ResponseDefinition:
    mode: str = "static"                                    # 响应模式：static 或 rephrase
    text: str | None = None                                 # 响应文本
    prompt: str | None = None                               # LLM 提示词（rephrase 模式）

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "ResponseDefinition":
        return cls(
            mode=str(data.get("mode", "static")),
            text=None if data.get("text") is None else str(data["text"]),
            prompt=None if data.get("prompt") is None else str(data["prompt"]),
        )


@dataclass(slots=True)
class SlotValidation:
    condition: str | None = None                                                    # 校验条件
    failure_response: ResponseDefinition | None = None                              # 失败响应


@dataclass(slots=True)
class FlowStep:
    """
    抽象 节点
    """
    id: str  # step_id
    type: FlowStepType  # step类型
    next: List[FlowStepLink] = field(default_factory=list)  # 下一步流程边 持有多个 Link
    description: str = ""   # step描述


@dataclass(slots=True)
class StartFlowStep(FlowStep):
    type: FlowStepType = FlowStepType.START

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "StartFlowStep":
        """
        将YAML配置转成开始流程节点对象
        :param data:
        :return:
        """
        return cls(**load_base_step_fields(data))


@dataclass(slots=True)
class ActionFlowStep(FlowStep):
    type: FlowStepType = FlowStepType.ACTION
    action: str = ""  # 动作名称
    args: Dict[str, Any] | str = field(default_factory=dict)  # 动作参数

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "ActionFlowStep":

        """
        将YAML转成ActionFlowStep流程对象
        :param data:
        :return:
        """

        # 1. 获取YAML动作流程的参数
        raw_args = data.get("args")

        args: Dict[str, Any] | str

        # 2. 如果参数是字符串
        if isinstance(raw_args, str):
            args = raw_args

        # 3. 如果参数是字典
        elif isinstance(raw_args, dict):
            args = raw_args

        else:
            args = {}
        return cls(action=str(data["action"]), args=args, **load_base_step_fields(data))


@dataclass(slots=True)
class CollectSlotStep(FlowStep):
    type: FlowStepType = FlowStepType.COLLECT
    slot_name: str = ""  # 要收集的槽位名称
    response: ResponseDefinition = field(default_factory=ResponseDefinition)  # 收集时的回复
    validation: Optional[SlotValidation] = None  # 槽位验证规则（可选）

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "CollectSlotStep":
        """
        将YAML转换成CollectSlotStep 收集槽位流程对象
        :param data:
        :return:
        """

        # 1. 获取 用户输入的槽位数据
        raw_rule = data.get("validation")

       # 2. 构建槽位校验对象
        validation = (
            SlotValidation(
                condition=(
                    None if raw_rule.get("condition") is None
                    else str(raw_rule["condition"])
                ),
                failure_response=(
                    ResponseDefinition.from_json(raw_rule["failure_response"])
                    if isinstance(raw_rule.get("failure_response"), dict)
                    else None
                ),
            )
            if raw_rule is not None else None
        )

        # 3. 获取响应
        raw_response = data.get("response")

        # 4. 响应内容
        if isinstance(raw_response, dict):
            response = ResponseDefinition.from_json(raw_response)
        else:
            response = ResponseDefinition(text=str(data.get("prompt", "")))
        return cls(
            slot_name=str(data["slot_name"]),
            response=response,
            validation=validation,
            **load_base_step_fields(data),
        )


@dataclass(slots=True)
class SetSlotsFlowStep(FlowStep):
    type: FlowStepType = FlowStepType.SET_SLOTS
    slots: List[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "SetSlotsFlowStep":
        normalized_slots = [
            {"key": str(slot_item["name"]), "value": slot_item["value"]}
            for slot_item in data.get("set_slots", [])
        ]
        return cls(slots=normalized_slots, **load_base_step_fields(data))


@dataclass(slots=True)
class EndFlowStep(FlowStep):
    type: FlowStepType = FlowStepType.END

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "EndFlowStep":
        return cls(**load_base_step_fields(data))


def step_from_json(data: Dict[str, Any]) -> FlowStep:
    step_type = FlowStepType(data["type"])
    parser = STEP_TYPE_TO_CLASS[step_type]
    return parser(data)


def load_base_step_fields(data: Dict[str, Any]) -> Dict[str, Any]:
    # 1. 获取流程节点类型 最后返回FlowStepType.枚举对象 如果传入的 JSON/字典数据不规范（比如拼写错误），这行代码会立刻报错拦截，防止脏数据流入后续逻辑。
    step_type = FlowStepType(data["type"])

    # 2. 加载流程节点字段
    return {
        "id": str(data["id"]),
        "type": step_type,
        "next": load_next_links(raw_next=data.get("next")),
        "description": str(data.get("description", "")),
    }


STEP_TYPE_TO_CLASS: Dict[
    FlowStepType, Callable[[Dict[str, Any]], FlowStep]
] = {
    FlowStepType.START: StartFlowStep.from_json,
    FlowStepType.ACTION: ActionFlowStep.from_json,
    FlowStepType.COLLECT: CollectSlotStep.from_json,
    FlowStepType.SET_SLOTS: SetSlotsFlowStep.from_json,
    FlowStepType.END: EndFlowStep.from_json,
}


def load_next_links(
        *,
        raw_next: Any,
) -> List[FlowStepLink]:
    """
    加载流程节点的边对象
    :param raw_next:
    :return:
    """

    # 1. 如果是顺序边对象列表
    if isinstance(raw_next, str):
        return [link_from_json(raw_next)]

    # 2. 如果是条件边
    links: List[FlowStepLink] = []
    for item in raw_next or []:
        links.append(link_from_json(item))

    # 3. 返回条件边对象列表
    return links
