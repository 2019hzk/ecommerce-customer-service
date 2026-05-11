from dataclasses import dataclass, field
from typing import Any


class FlowStepResult:
    """
    Base class for flow step execution results.
    流程步骤执行结果
    """


class FlowContinue(FlowStepResult):
    """
    Continue advancing to the next step. 继续推进到下一步

    """

    def __init__(self, has_flow_ended: bool = False) -> None:
        self.has_flow_ended = has_flow_ended  # 是否触发了 flow 结束


@dataclass(slots=True)
class FlowPause(FlowStepResult):
    """Pause flow advancement and return the next action to run."""

    action_name: str                                                        # 下一步行动名字
    action_kwargs: dict[str, Any] = field(default_factory=dict)             # 下一步行动参数
