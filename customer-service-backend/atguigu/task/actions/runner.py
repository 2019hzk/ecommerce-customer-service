from typing import Optional

from atguigu.task.actions.base import ActionRegistry, ActionResult
from atguigu.domain.state import DialogueState


class ActionRunner:
    """Execute actions requested by the flow executor."""

    def __init__(
        self,
        registry: Optional[ActionRegistry] = None,
    ) -> None:
        self.registry = registry or ActionRegistry() # 注册中心

    async def run(
        self,
        action_name: str,
        state: DialogueState,
        **action_kwargs: object,
    ) -> ActionResult:

        #  1. 判断行动名是否在注册中心中
        if self.registry.has(action_name):
        # 1.1 从注册中心中获取ActionListener 或者ActionResponse
            action = self.registry.get(action_name)
        # 1.2 执行对于的run方法
            return await action.run(state, **action_kwargs)

        # 1.3 如果不在 抛出异常
        raise ValueError(
            f"Action '{action_name}' is not registered."
        )
