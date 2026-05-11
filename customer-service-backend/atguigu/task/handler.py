from typing import List

from atguigu.task.actions.runner import ActionRunner
from atguigu.task.commands.models import Command
from atguigu.task.commands.processor import CommandProcessor
from atguigu.domain.state import DialogueState, Turn
from atguigu.task.flow.executor import FlowExecutor
from atguigu.task.flow.model import FlowsList


class TaskHandler:
    def __init__(
        self,
        flows: FlowsList,                        # 流程列表对象
        command_processor: CommandProcessor,     # 意图命令处理器
        flow_executor: FlowExecutor,             # 流程执行器
        action_runner: ActionRunner,             # action动作执行器
        max_steps: int = 1000,
    ) -> None:
        self.flows = flows
        self.command_processor = command_processor
        self.flow_executor = flow_executor
        self.action_runner = action_runner
        self.max_steps = max_steps

    async def handle(
        self,
        commands: List[Command],
        state: DialogueState,
        turn: Turn,
    ) -> None:
        """
        任务执行

        1、先让 CommandProcessor 修改 state（创建任务、设置槽位）
        2、再让 FlowExecutor 推进流程并执行 action。
        :param commands:
        :param state: 对话状态对象
        :param turn:
        :return:
        """
        if commands:
            self.command_processor.run(commands, state, self.flows)

        run = await self.flow_executor.run_task(
            state, self.flows, self.action_runner,
            max_steps=self.max_steps,
        )
        turn.assistant_messages.extend(run.messages)
