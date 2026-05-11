from dataclasses import dataclass, field
from typing import Any, Dict
""""
  flow_id: return_flow (退货流程)
  │
  ├── step_id: init              (初始化)
  ├── step_id: collect_order_id  (收集订单号)    ← 当前执行到这里
  ├── step_id: verify_order      (验证订单)
  ├── step_id: confirm_return    (确认退货)
  └── step_id: complete          (完成)




"""

@dataclass(slots=True)
class TaskContext:
    """
    业务任务执行快照（对应用户发起的对话流程）。
    flow_id 在整个流程中不变，step_id 随着流程推进不断变化。
    用户发起退货流程
    task = TaskContext(
      flow_id="return_flow",        # 整个退货流程
      step_id="collect_order_id",   # 当前正在收集订单号这一步
      slots={"order_id": None}      # 这一步需要收集的数据
  )

    """

    flow_id: str                                                                         # 业务流程ID
    step_id: str | None = None                                                           # 流程中的某个节点ID  (流程走到哪 )
    slots: Dict[str, Any] = field(default_factory=dict)                                  #  这一步需要收集的数据  是整个任务的累积槽位数据，不是某一步独有的。 (已经收集了什么)

    def context_dict(self) -> Dict[str, Any]:
        return {}

    def to_dict(self) -> Dict[str, Any]:
        return {"flow_id": self.flow_id, "step_id": self.step_id, "slots": dict(self.slots)}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskContext":

        return cls(
            flow_id=data["flow_id"],
            step_id=data.get("step_id"),
            slots=dict(data.get("slots", {})),
        )


@dataclass(slots=True)
class SystemContext:
    """系统流程执行快照（对应系统发起的交互，如收集信息、确认、纠错等）。"""

    flow_id: str                                            # 系统流程ID
    step_id: str | None = None                              # 系统流程中的某个节点ID

    def context_dict(self) -> Dict[str, Any]:
        return {}

    def to_dict(self) -> Dict[str, Any]:
        return {"type": "base", "flow_id": self.flow_id, "step_id": self.step_id}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SystemContext":
        """
            统一的反序列化入口
            看 data["type"] 决定实例化哪种具体子类（collect/started/resumed/...）。
        :param data:
        :return:
        """

        if cls is SystemContext:
            subcls = _SYSTEM_CONTEXT_TYPES.get(data.get("type", ""), SystemContext)
            if subcls is not SystemContext:
                return subcls.from_dict(data)
        return cls(flow_id=data.get("flow_id", ""), step_id=data.get("step_id"))


@dataclass(slots=True)
class CollectSystemContext(SystemContext):
    """
    系统流程：收集槽位信息（system_collect_information）。
    CollectSystemContext = 收集信息的系统流程上下文
    """

    flow_id: str = "system_collect_information"
    slot_name: str = ""                                     #   要收集的槽位名称 (如 "order_id")
    response: Dict[str, Any] = field(default_factory=dict)  #   收集到的响应数据

    def context_dict(self) -> Dict[str, Any]:
        return {"slot_name": self.slot_name, "response": dict(self.response)}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "collect",
            "flow_id": self.flow_id,
            "step_id": self.step_id,
            "slot_name": self.slot_name,
            "response": dict(self.response),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CollectSystemContext":
        return cls(
            step_id=data.get("step_id"),
            slot_name=data.get("slot_name", ""),
            response=dict(data.get("response", {})),
        )


@dataclass(slots=True)
class StartedSystemContext(SystemContext):
    """系统流程：告知用户新任务已开始（system_task_started）。"""

    flow_id: str = "system_task_started"    # 系统流程ID
    started_flow_id: str = ""      # 开始的业务流程ID
    started_flow_name: str = ""    # 开始的业务流程名字

    def context_dict(self) -> Dict[str, Any]:
        return {
            "started_flow_id": self.started_flow_id,
            "started_flow_name": self.started_flow_name,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "started",
            "flow_id": self.flow_id,
            "step_id": self.step_id,
            "started_flow_id": self.started_flow_id,
            "started_flow_name": self.started_flow_name,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StartedSystemContext":
        return cls(
            step_id=data.get("step_id"),
            started_flow_id=data.get("started_flow_id", ""),
            started_flow_name=data.get("started_flow_name", ""),
        )


@dataclass(slots=True)
class ResumedSystemContext(SystemContext):
    """系统流程：告知用户恢复之前的任务（system_task_resumed）。"""

    flow_id: str = "system_task_resumed"
    resumed_flow_id: str = ""
    resumed_flow_name: str = ""

    def context_dict(self) -> Dict[str, Any]:
        return {
            "resumed_flow_id": self.resumed_flow_id,
            "resumed_flow_name": self.resumed_flow_name,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "resumed",
            "flow_id": self.flow_id,
            "step_id": self.step_id,
            "resumed_flow_id": self.resumed_flow_id,
            "resumed_flow_name": self.resumed_flow_name,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ResumedSystemContext":
        return cls(
            step_id=data.get("step_id"),
            resumed_flow_id=data.get("resumed_flow_id", ""),
            resumed_flow_name=data.get("resumed_flow_name", ""),
        )


@dataclass(slots=True)
class CanceledSystemContext(SystemContext):
    """系统流程：告知用户任务已取消（system_task_canceled）。"""

    flow_id: str = "system_task_canceled"
    canceled_flow_id: str = ""
    canceled_flow_name: str = ""

    def context_dict(self) -> Dict[str, Any]:
        return {
            "canceled_flow_id": self.canceled_flow_id,
            "canceled_flow_name": self.canceled_flow_name,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "canceled",
            "flow_id": self.flow_id,
            "step_id": self.step_id,
            "canceled_flow_id": self.canceled_flow_id,
            "canceled_flow_name": self.canceled_flow_name,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CanceledSystemContext":
        return cls(
            step_id=data.get("step_id"),
            canceled_flow_id=data.get("canceled_flow_id", ""),
            canceled_flow_name=data.get("canceled_flow_name", ""),
        )


@dataclass(slots=True)
class InterruptedSystemContext(SystemContext):
    """系统流程：告知用户当前任务被打断（system_task_interrupted）。"""

    flow_id: str = "system_task_interrupted"
    interrupted_flow_id: str = ""
    interrupted_flow_name: str = ""
    started_flow_id: str = ""
    started_flow_name: str = ""

    def context_dict(self) -> Dict[str, Any]:
        return {
            "interrupted_flow_id": self.interrupted_flow_id,
            "interrupted_flow_name": self.interrupted_flow_name,
            "started_flow_id": self.started_flow_id,
            "started_flow_name": self.started_flow_name,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "interrupted",
            "flow_id": self.flow_id,
            "step_id": self.step_id,
            "interrupted_flow_id": self.interrupted_flow_id,
            "interrupted_flow_name": self.interrupted_flow_name,
            "started_flow_id": self.started_flow_id,
            "started_flow_name": self.started_flow_name,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "InterruptedSystemContext":
        return cls(
            step_id=data.get("step_id"),
            interrupted_flow_id=data.get("interrupted_flow_id", ""),
            interrupted_flow_name=data.get("interrupted_flow_name", ""),
            started_flow_id=data.get("started_flow_id", ""),
            started_flow_name=data.get("started_flow_name", ""),
        )


@dataclass(slots=True)
class CannotHandleSystemContext(SystemContext):
    """系统流程：无法处理当前请求（system_cannot_handle）。"""

    flow_id: str = "system_cannot_handle"
    reason: str | None = None

    def context_dict(self) -> Dict[str, Any]:
        return {"reason": self.reason}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "cannot_handle",
            "flow_id": self.flow_id,
            "step_id": self.step_id,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CannotHandleSystemContext":
        return cls(step_id=data.get("step_id"), reason=data.get("reason"))


@dataclass(slots=True)
class CompletedSystemContext(SystemContext):
    """系统流程：任务完成收尾（system_completed）。"""

    flow_id: str = "system_completed"
    previous_flow_name: str = ""

    def context_dict(self) -> Dict[str, Any]:
        return {"previous_flow_name": self.previous_flow_name}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "completed",
            "flow_id": self.flow_id,
            "step_id": self.step_id,
            "previous_flow_name": self.previous_flow_name,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CompletedSystemContext":
        return cls(step_id=data.get("step_id"), previous_flow_name=data.get("previous_flow_name", ""))


_SYSTEM_CONTEXT_TYPES: Dict[str, type] = {
    "collect": CollectSystemContext,
    "started": StartedSystemContext,
    "resumed": ResumedSystemContext,
    "canceled": CanceledSystemContext,
    "interrupted": InterruptedSystemContext,
    "cannot_handle": CannotHandleSystemContext,
    "completed": CompletedSystemContext,
}
