import time
from dataclasses import dataclass
from enum import Enum
from typing import List

from atguigu.domain.message import Message, MessageType, ProcessResult
from atguigu.task.commands.models import Command, SetSlotsCommand
from atguigu.task.flow.steps import CollectSlotStep
from atguigu.task.flow.model import FlowsList
from atguigu.task.handler import TaskHandler
from atguigu.knowledge.intents import KnowledgeIntent
from atguigu.planning.planner import TurnPlanner
from atguigu.planning.clarify import ClarifyResponder
from atguigu.chitchat.handler import ChitchatHandler
from atguigu.knowledge.handler import KnowledgeHandler
from atguigu.domain.contexts import CollectSystemContext
from atguigu.domain.state import DialogueState, Turn
from atguigu.planning.validator import TurnPlanValidator


class TrackType(str, Enum):
    TASK = "task"
    KNOWLEDGE = "knowledge"
    CHITCHAT = "chitchat"


@dataclass(slots=True)
class DialogueConfig:
    """流程执行限制与会话超时设置。"""

    max_flow_steps: int = 1000
    session_timeout_seconds: float = 60.0 * 60.0


class DialogueEngine:
    """无状态对话引擎：接收消息和当前状态，驱动流程并返回结果。

    不做任何 I/O。状态的加载与保存由 DialogueService 负责。
    """

    def __init__(
            self,
            flows: FlowsList,                               #  流程列表
            knowledge_intents: list[KnowledgeIntent],       #  知识与意图注册表
            turn_planner: TurnPlanner,                      #  本轮计划
            task_handler: TaskHandler,
            knowledge_handler: KnowledgeHandler,
            chitchat_handler: ChitchatHandler,
            clarify_responder: ClarifyResponder,
            turn_plan_validator: TurnPlanValidator,
            config: DialogueConfig
    ) -> None:
        self.flows = flows
        self.knowledge_intents = knowledge_intents
        self.turn_planner = turn_planner
        self.task_handler = task_handler
        self.knowledge_handler = knowledge_handler
        self.chitchat_handler = chitchat_handler
        self.clarify_responder = clarify_responder
        self.turn_plan_validator = turn_plan_validator
        self.config = config

    async def process(self, message: Message, state: DialogueState) -> ProcessResult:
        """处理一条消息，直接修改 state，返回本轮结果。"""

        # 1. 准备session
        self._prepare_session(state)

        # 2. 开启turn(这一步没有将turn对象和session对象绑定在一起)
        turn = self._begin_turn(state, message)

        # 3. 如果消息类型是对象
        if message.type is MessageType.OBJECT:
            # 3.1 赋值给DialogueState作为属性
            state.set_focused_object(message.object)

        intent: str | None = None

        # 4. 如果消息类型是文本
        if message.type is MessageType.TEXT:

            turn_plan = await self.turn_planner.predict(message, state, self.flows, self.knowledge_intents)
            validation = self.turn_plan_validator.validate(
                turn_plan, state=state, flows=self.flows, knowledge_intents=self.knowledge_intents,
            )
            if not validation.valid:
                return await self._finish_with_clarify(
                    message=message, state=state, turn=turn,
                    reason=validation.reason,
                    clarify_target=validation.clarify_target,
                    clarify_message=validation.clarify_message,
                )
            if validation.selected_track == "task":
                commands: List[Command] = list(turn_plan.task.commands if turn_plan.task is not None else [])
                track_type = TrackType.TASK
            elif validation.selected_track == "knowledge":
                commands = []
                track_type = TrackType.KNOWLEDGE
                intent = turn_plan.knowledge.intent if turn_plan.knowledge else None
            else:

                commands = []
                track_type = TrackType.CHITCHAT

        # 5. 消息类型是对象
        else:
            object_clarify_message = self._render_object_clarify_message(
                message=message, state=state, flows=self.flows,
            )
            if object_clarify_message is not None:
                return await self._finish_with_clarify(
                    message=message, state=state, turn=turn,
                    reason="unclear_user_intent",
                    clarify_target="user_intent",
                    clarify_message=object_clarify_message,
                )
            commands = self._resolve_object_commands(
                message=message, state=state, flows=self.flows,
            )
            track_type = TrackType.TASK

        if track_type is TrackType.TASK:
            await self.task_handler.handle(commands=commands, state=state, turn=turn)
        elif track_type is TrackType.KNOWLEDGE:
            state.pause_active_task()
            turn.assistant_messages.extend(
                await self.knowledge_handler.handle(message=message, state=state, intent=intent)
            )
        else:
            state.pause_active_task()
            turn.assistant_messages.extend(await self.chitchat_handler.handle(message=message, state=state))

        committed_turn = state.commit_pending_turn()
        if committed_turn is None:
            raise ValueError("No pending turn available for commit.")

        return ProcessResult(
            sender_id=message.sender_id,
            message_id=message.message_id,
            messages=_enrich_suggestions(turn.assistant_messages),
        )

    # ── 内部方法 ──────────────────────────────────────────────────────────────

    def _prepare_session(self, state: DialogueState) -> None:

        # 1. 获取当前session对象
        session = state.current_session()
        now = time.time()

        # 2. session不存在
        if session is None:
            # 2.1 开启session
            state.start_session()
            # 2.2 返回
            return

        # 3. session存在&session关闭
        if session.is_closed():

            # 3.1 重置会话session
            state.reset_runtime_state_for_new_session()

            # 3.2 开启session
            state.start_session()
            return

        # 4. session存在 & session 未关闭 & 大于超时时间（如果没有超时 继续复用当前session 如果超时了）
        if now - session.last_activity_at > self.config.session_timeout_seconds:

            # 4.1 关闭当前session（修改session关闭时间 重置current_session_id=None）
            state.close_current_session()

            # 4.2 重置当前state
            state.reset_runtime_state_for_new_session()

            # 4.3 开启session
            state.start_session()

    @staticmethod
    def _begin_turn(state: DialogueState, message: Message) -> Turn:
        """
        这是一个严格的 begin → commit 生命周期。如果引擎内部某个代码路径出现了 bug——比如某个 handler 里又调了一次 _begin_turn，
        或者某次异常恢复后意外重入——这个 guard 会立刻抛异常，防止第一个 pending_turn
        被静默覆盖导致对话丢失。

        :param state:
        :param message:
        :return:
        """
        if state.pending_turn is not None:
            raise ValueError(
                "Cannot start a new turn while another pending turn exists."
            )
        return state.begin_turn(message)

    async def _finish_with_clarify(
            self,
            *,
            message: Message,
            state: DialogueState,
            turn: Turn,
            reason: str | None,
            clarify_target: str | None,
            clarify_message: str | None,
    ) -> ProcessResult:
        messages = await self.clarify_responder.respond(
            message=message, state=state,
            reason=reason,
            clarify_target=clarify_target,
            fallback_message=clarify_message,
        )
        turn.assistant_messages.extend(messages)
        state.commit_pending_turn()
        return ProcessResult(
            sender_id=message.sender_id,
            message_id=message.message_id,
            messages=_enrich_suggestions(turn.assistant_messages),
        )

    def _resolve_object_commands(
            self,
            message: Message,
            state: DialogueState,
            flows: FlowsList,
    ) -> List[Command]:
        message_object = message.object
        if message_object is None:
            return []

        object_type = message_object.type.strip().lower()
        collect_slot_name = self._current_collect_slot_name(state=state, flows=flows)

        if object_type == "order":
            if collect_slot_name == "order_number":
                return [SetSlotsCommand(slots={"order_number": message_object.id})]
            return []

        if object_type == "product":
            if collect_slot_name == "product_id":
                return [SetSlotsCommand(slots={"product_id": message_object.id})]
            return []

        return []

    def _render_object_clarify_message(
            self,
            message: Message,
            state: DialogueState,
            flows: FlowsList,
    ) -> str | None:
        if message.type is not MessageType.OBJECT:
            return None

        message_object = message.object
        if message_object is None:
            return None

        object_type = message_object.type.strip().lower()
        if object_type not in {"order", "product"}:
            return None

        collect_slot_name = self._current_collect_slot_name(state=state, flows=flows)
        if object_type == "order" and collect_slot_name == "order_number":
            return None
        if object_type == "product" and collect_slot_name == "product_id":
            return None

        if object_type == "order":
            return "我已经收到这个订单了。你想查订单状态、查物流，还是申请退款呢？"
        return "我已经收到这个商品了。你想了解它的商品信息、发货情况，还是售后相关问题呢？"

    @staticmethod
    def _current_collect_slot_name(
            state: DialogueState,
            flows: FlowsList,
    ) -> str | None:

        # 1.  第一层：从系统流程上下文中查找
        if isinstance(state.active_system_flow, CollectSystemContext):
            return state.active_system_flow.slot_name or None

        active_task = state.active_task
        if active_task is None:
            return None
        current_flow = flows.flow_by_id(active_task.flow_id)
        if current_flow is None:
            return None
        current_step = current_flow.step_by_id(active_task.step_id)

        # 第二层：从业务任务上下文（流程定义）中查找
        # 防御性兜底，处理异常场景：
        # 1. 状态从数据库恢复时不一致（系统流程丢了但任务步骤还在）
        # 2. 异常/崩溃后状态残留
        # 3. 未来有人写了外部清除 active_system_flow 的代码
        if not isinstance(current_step, CollectSlotStep):
            return None
        return current_step.slot_name


_SUGGESTION_POOL = [
    "我要退款",
    "查订单状态",
    "退换货政策",
    "物流到哪里了",
    "商品推荐",
    "怎么联系人工客服",
    "优惠券怎么领",
    "发货要多久",
]


def _enrich_suggestions(messages: list) -> list:
    """为文本类型的 BotMessage 附加推荐追问（如果尚未设置）。"""
    import random
    for msg in messages:
        if hasattr(msg, 'text') and msg.text and not msg.suggestions:
            count = random.randint(2, 3)
            msg.suggestions = random.sample(_SUGGESTION_POOL, count)
    return messages
