from dataclasses import dataclass
from datetime import datetime
import json
from typing import Any, Dict, List

from langchain_core.output_parsers import StrOutputParser

from atguigu.domain.message import Message, MessageType
from atguigu.task.flow.model import FlowsList
from atguigu.task.flow.steps import CollectSlotStep
from atguigu.domain.state import DialogueState
from atguigu.knowledge.intents import KnowledgeIntent
from atguigu.planning.plan import TurnPlan
from atguigu.planning.parser import TurnPlanParser
from atguigu.prompts import load_prompt_template
from atguigu.prompts.transcript import TranscriptBuilder


@dataclass(slots=True)
class TurnPlannerConfig:
    """Configuration for the default turn planner."""

    max_history_turns: int | None = 20  # 最大历史对话轮次
    allow_blank_user_messages: bool = False  # 运行用户消息为空
    prompt_name: str = "planning/turn_plan_v1"


class TurnPlanner:
    """Prompt-oriented turn-plan generator."""

    def __init__(
            self,
            *,
            llm: Any,
            config: TurnPlannerConfig | None = None,
            transcript_builder: TranscriptBuilder | None = None,
            turn_plan_parser: TurnPlanParser | None = None,
            output_parser: StrOutputParser | None = None,
    ) -> None:
        self.llm = llm
        self.config = config or TurnPlannerConfig()
        self.transcript_builder = transcript_builder or TranscriptBuilder()
        self.turn_plan_parser = turn_plan_parser or TurnPlanParser()
        self.output_parser = output_parser or StrOutputParser()
        self.prompt = self._load_prompt()

    async def predict(
            self,
            message: Message,
            state: DialogueState,
            flows: FlowsList,
            knowledge_intents: list[KnowledgeIntent] | None = None,
    ) -> TurnPlan:
        """
        职责： 路由分析
        :param message: 输入消息
        :param state:   对话状态DialogueState
        :param flows:   流程列表
        :param knowledge_intents: 知识清单注册表
        :return:
        """

        # 1. 校验输入消息
        self._validate_message(message)

        # 2. 构建提示词输入
        prompt_inputs = self.build_prompt_inputs(message, state, flows, knowledge_intents)

        # 3.
        return await self.predict_from_prompt_inputs(
            message=message,
            state=state,
            flows=flows,
            prompt_inputs=prompt_inputs,
        )

    def build_prompt_inputs(
            self,
            message: Message,
            state: DialogueState,
            flows: FlowsList,
            knowledge_intents: list[KnowledgeIntent] | None = None,
    ) -> Dict[str, Any]:
        """
        构建输入提示词
        :param message:  用户输入消息
        :param state:    DialogueState对话状态
        :param flows:    系统流程
        :param knowledge_intents: 知识意图注册表
        :return:
        """

        # 1、 获取已经完成的对话轮次
        completed_turns = state.recent_turns(self.config.max_history_turns)

        # 2、 构建已经完成的turn的Q_A(记录本)
        transcript = self.transcript_builder.build_transcript(
            completed_turns
        )

        # 3. 构建当前对话
        current_conversation = self.transcript_builder.append_user_message(
            transcript, message
        )

        # 4. 构建新的业务任务
        active_task = state.active_task

        # 5. 获取当前流程（根据任务的流程ID 获取当前流程对象）
        current_flow = flows.flow_by_id(active_task.flow_id) if active_task else None

        # 6. 构建任务提示词状态
        active_task_state = self._build_task_prompt_state(
            task=active_task,
            state=state,
            flows=flows,
        )

        # 7. 中断任务状态
        interrupted_task_states = [
            self._build_task_prompt_state(task=task, state=state, flows=flows)
            for task in state.paused_tasks
        ]

        flow_slots = list(active_task_state.get("slots", [])) if active_task_state else []
        transcript = self._append_session_slot_context(
            transcript=transcript,
            current_flow=current_flow,
            flow_slots=flow_slots,
        )

        # 8. 构建流程JSON
        available_flows_json = json.dumps(
            {"flows": [self._flow_to_prompt_dict(flow) for flow in flows]},
            ensure_ascii=False,
        )
        # 9. 构建当前激活任务JSON
        active_task_json = (
            json.dumps(active_task_state, ensure_ascii=False)
            if active_task_state is not None
            else "null"
        )

        # 10. 构建中断任务JSON
        interrupted_tasks_json = json.dumps(
            interrupted_task_states,
            ensure_ascii=False,
        )

        # 11. 为订单和商品构建引导JSON
        task_bootstrap_json = json.dumps(
            self._build_task_bootstrap_state(state=state, flows=flows),
            ensure_ascii=False,
        )


        fo = state.focused_object
        # 12. 单独获取聚焦对象
        focused_object_json = json.dumps(
            {"type": fo.type, "id": fo.id, "title": fo.title, "attributes": fo.attributes}
            if fo is not None else None,
            ensure_ascii=False,
        )


        # 13. 知识意图JSON
        knowledge_intents_json = json.dumps(
            [{"id": i.id, "description": i.description} for i in (knowledge_intents or [])],
            ensure_ascii=False,
        )
        now = datetime.now().astimezone()


        return {
            "current_date": now.strftime("%d %B, %Y"),    # 当前日期
            "current_time": now.strftime("%H:%M:%S"),     # 当前时间
            "current_timezone": now.tzname(),             # 当前时区
            "current_day": now.strftime("%A"),            # 当前天
            "current_conversation": current_conversation, # 当前对话
            "user_message": message.text or "",
            "available_flows_json": available_flows_json, # 可用的JSON
            "active_task_json": active_task_json,         # 当前任务JSON
            "interrupted_tasks_json": interrupted_tasks_json, # 中断任务JSON
            "task_bootstrap_json": task_bootstrap_json,
            "focused_object_json": focused_object_json,
            "knowledge_intents_json": knowledge_intents_json,
        }

    @staticmethod
    def _append_session_slot_context(
            *,
            transcript: str,
            current_flow: Any,
            flow_slots: List[Dict[str, Any]],
    ) -> str:
        if current_flow is not None or not flow_slots:
            return transcript

        slot_lines = []
        for slot_item in flow_slots:
            value = slot_item.get("value")
            if value in (None, ""):
                continue
            slot_lines.append(f"{slot_item.get('name')}={value}")
        if not slot_lines:
            return transcript

        context_line = "SYSTEM: 当前会话已保留上下文：" + "；".join(slot_lines)
        if not transcript:
            return context_line
        return f"{transcript}\n{context_line}"

    async def predict_from_prompt_inputs(
            self,
            *,
            message: Message,
            state: DialogueState,
            flows: FlowsList,
            prompt_inputs: Dict[str, Any],
    ) -> TurnPlan:
        chain = self.prompt | self.llm | self.output_parser
        llm_output = await chain.ainvoke(prompt_inputs)
        return self.turn_plan_parser.parse(llm_output)

    def _validate_message(self, message: Message) -> None:

        # 1. 校验消息类型
        if message.type is not MessageType.TEXT:
            raise ValueError(
                "TurnPlanner only accepts user text messages."
            )

        # 2. 校验系统是否允许空消息
        if self.config.allow_blank_user_messages:
            return

        # 3. 非空验证 (message.text=None 则视为"")
        if (message.text or "").strip():
            return

        raise ValueError("User message text must not be empty.")

    @staticmethod
    def _flow_to_prompt_dict(flow: Any) -> Dict[str, Any]:
        return {
            "id": flow.id,
            "name": flow.readable_name() if hasattr(flow, "readable_name") else flow.id,
            "description": flow.description or "",
            "slots": [
                {
                    "name": slot.name,
                    "description": getattr(slot, "description", "") or "",
                }
                for slot in getattr(flow, "slots", [])
            ],
        }

    def _build_flow_slots(
            self,
            *,
            task: Any,
            state: DialogueState,
            flows: FlowsList,
            current_flow: Any,
    ) -> List[Dict[str, Any]]:
        """
        构建流程槽位
        :param task:  当前任务对象
        :param state: 当前对话状态对象
        :param flows: 流程列表对象
        :param current_flow: 当期流程对象
        :return:
        """
        result: List[Dict[str, Any]] = []
        seen_names: set[str] = set()

        # 1. 获取当前流程槽位定义对象
        slot_defs = (
            list(current_flow.slots)
            if current_flow is not None and getattr(current_flow, "slots", None)
            else []
        )

        # 2. 获取当前任务的所有槽位
        task_slots = dict(getattr(task, "slots", {}) or {})

        # 3. 获取当前任务槽位名和槽位值
        # `Flow.slots` 只包含 CollectSlotStep 声明的槽位定义，但 `task.slots` 里还有 Action 执行后回写的衍生数据（如查单返回的订单状态、物流信息）。
        # 额外循环把这些"有值但流程未声明"的槽位补进来，让 LLM 看到任务的完整状态。
        for slot_name, slot_value in task_slots.items():
            if slot_value in (None, ""):
                continue
            slot_def = flows.slot_by_name(slot_name)
            if slot_def is None:
                continue
            slot_defs.append(slot_def)

        # 4. 遍历合并的槽位对象列表
        for slot_def in slot_defs:
            # 4.1 对槽位名字去重
            if slot_def.name in seen_names:
                continue

            # 4.2 将槽位名字添加到set集合中
            seen_names.add(slot_def.name)

            # 4.3 存储槽位对象的字典结构
            result.append(
                {
                    "name": slot_def.name,  # FlowSlot对象获取
                    "value": state.get_slot_from_task(task, slot_def.name),  #
                    "type": slot_def.type,  # FlowSlot对象获取
                    "description": slot_def.description,  # FlowSlot对象获取
                }
            )

        # 5. 返回
        return result

    def _build_task_prompt_state(
            self,
            *,
            task: Any,
            state: DialogueState,
            flows: FlowsList,
    ) -> Dict[str, Any] | None:

        # 1. 判断当前任务  如果当前任务是None 直接返回None
        if task is None:
            return None

        # 2. 获取当前任务对应的流程(根据流程ID)
        flow = flows.flow_by_id(task.flow_id)

        # 3. 获取当前流程的当前阶段
        current_step = (
            flow.step_by_id(task.step_id)  # 根据任务的阶段ID获取当前任务流程的步骤对象
            if flow is not None and task.step_id
            else None
        )

        requested_slot = None
        requested_slot_description = ""

        #  4. 当前阶段是否是收集槽位阶段
        if isinstance(current_step, CollectSlotStep):
            # 4.1 获取当前槽位名字
            requested_slot = current_step.slot_name

            # 4.2 获取当前槽位描述
            requested_slot_description = current_step.description

        # 5. 构建流程槽位
        flow_slots = self._build_flow_slots(
            task=task,
            state=state,
            flows=flows,
            current_flow=flow,
        )

        # 6. 返回任务状态提示词
        return {
            "flow_id": task.flow_id,  # 流程ID
            "flow_name": flow.readable_name() if flow is not None else task.flow_id,
            "step_id": task.step_id,  # 阶段ID
            "requested_slot": requested_slot,  # 请求的槽位
            "requested_slot_description": requested_slot_description,  # 请求的槽位描述
            "slots": flow_slots,  # 流程的槽位
        }

    @staticmethod
    def _build_task_bootstrap_state(
            *,
            state: DialogueState,
            flows: FlowsList,
    ) -> Dict[str, Any]:
        """
        职责：
         当用户点击了一个订单卡片或商品卡片时，state.focused_object 被设置。
         这个方法告诉 LLM："用户当前聚焦了这个对象，你可以用哪些流程来服务它，以及流程启动时槽位可以预填什么值。"
        :param state:
        :param flows:
        :return:

         {
            "focused_object": {...},
            "flow_bootstrap_hints": [
                {"flow_id": "order_status_query",  "slots": {"order_number": "E2024001"}},
                {"flow_id": "logistics_tracking",  "slots": {"order_number": "E2024001"}},
                {"flow_id": "refund_request",      "slots": {"order_number": "E2024001"}},
                ]
        }

    这个信息被序列化为 task_bootstrap_json 塞进 LLM prompt。
    LLM 看到后就知道：用户手上有订单 E2024001，可以查状态、查物流、申请退款，而且 order_number 不需要再问用户，已经可以从
  focused_object 拿到。


        """

        focused_object = state.focused_object
        if focused_object is None:
            return {"focused_object": None, "flow_bootstrap_hints": []}

        focused_object_payload = {
            "type": focused_object.type,
            "id": focused_object.id,
            "title": focused_object.title,
            "attributes": focused_object.attributes,
        }

        if focused_object.type == "order":
            candidate_hints = [
                ("order_status_query", {"order_number": focused_object.id}),
                ("logistics_tracking", {"order_number": focused_object.id}),
                ("refund_request", {"order_number": focused_object.id}),
            ]
        elif focused_object.type == "product":
            candidate_hints = [
                ("similar_product_recommendation", {"product_id": focused_object.id}),
            ]
        else:
            candidate_hints = []


        flow_bootstrap_hints = [
            {"flow_id": flow_id, "slots": slots}
            for flow_id, slots in candidate_hints
            if flows.flow_by_id(flow_id) is not None  # 这个 if 是防御性兜底——只推荐实际存在的流程，避免硬编码和外部配置不一致时炸掉。
        ]
        return {
            "focused_object": focused_object_payload,
            "flow_bootstrap_hints": flow_bootstrap_hints,
        }

    def _load_prompt(self):
        return load_prompt_template(self.config.prompt_name)
