from typing import Any
from atguigu.task.actions.builtin.registry import register_builtin_actions
from atguigu.task.actions.custom.registry import register_custom_actions
from atguigu.task.actions.runner import ActionRunner


def build_action_runner(
        llm: Any | None = None,
        include_custom_actions: bool = True,
) -> ActionRunner:


    # 1. 实例化ActionRunner对象(行动可运行对象)
    action_runner = ActionRunner()

    #  2. 注册ActionListen 和ActionResponse对象到ActionRunner中
    register_builtin_actions(action_runner, llm=llm)

    # 3. 注册自定义的Action
    if include_custom_actions:
        register_custom_actions(action_runner)
    return action_runner
