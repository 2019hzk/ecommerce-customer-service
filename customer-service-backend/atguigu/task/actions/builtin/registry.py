from typing import Any

from atguigu.task.actions.builtin.action_listen import ActionListen
from atguigu.task.actions.builtin.action_response import ActionResponse
from atguigu.task.actions.runner import ActionRunner


def register_builtin_actions(
        action_runner: ActionRunner,
        llm: Any | None = None,
) -> ActionRunner:
    for action in (
            ActionListen(),
            ActionResponse(llm=llm),
    ):
        # 将ActionListen和ActionResponse对象注册到ActionRunner中
        action_runner.registry.register(action)


    return action_runner
