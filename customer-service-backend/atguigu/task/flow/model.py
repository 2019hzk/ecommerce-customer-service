from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional

from atguigu.task.flow.steps import (
    CollectSlotStep,
    FlowStep,
    StartFlowStep,
)


@dataclass(slots=True)
class FlowSlot:
    """
    流程槽位
    """
    name: str  # 槽位名字
    type: str = "any"  # 槽位类型
    label: str = ""  # 槽位标签
    description: str = ""  # 槽位描述


@dataclass(slots=True)
class Flow:
    """
    流程
    """
    id: str                                                 # 流程id
    description: str = ""                                   # 流程描述
    steps: List[FlowStep] = field(default_factory=list)     # 流程的步骤
    slots: List[FlowSlot] = field(default_factory=list)     # 流程的槽位(流程的槽位)
    name: str | None = None                                 # 流程的名字

    def readable_name(self) -> str:
        """
        职责：返回流程的名字
        :return:
        """
        return self.name or self.id

    def step_by_id(self, step_id: str | None) -> Optional[FlowStep]:
        """
        职责：根据步骤ID 返回指定流程下的指定步骤
        :param step_id:
        :return:
        """
        # 1. 判断步骤ID
        if step_id is None:
            return None

        # 2. 获取指定步骤ID的流程步骤对象
        for step in self.steps:
            if step.id == step_id:
                return step

       # 3. 返回默认None
        return None

    def start_step(self) -> Optional[StartFlowStep]:
        """
        职责：返回流程的开始流程步骤对象
        :return:
        """
        for step in self.steps:
            if isinstance(step, StartFlowStep):
                return step
        return None

    def collect_steps(self) -> List[CollectSlotStep]:
        """
        职责：返回流程中所有的收集步骤对象列表
        :return:
        """
        return [
            step for step in self.steps if isinstance(step, CollectSlotStep)
        ]


@dataclass(slots=True)
class FlowsList:

    """
    流程列表
    """
    flows: List[Flow] = field(default_factory=list)                 # 所有流程对象列表
    slots: Dict[str, FlowSlot] = field(default_factory=dict)        # 所有槽位流程槽位对象列表

    def __iter__(self) -> Iterator[Flow]:
        return iter(self.flows)

    def __len__(self) -> int:
        return len(self.flows)

    def flow_by_id(self, flow_id: str) -> Optional[Flow]:
        """
        职责：根据流程ID 获取流程对象
        :param flow_id:
        :return:
        """
        for flow in self.flows:
            if flow.id == flow_id:
                return flow
        return None

    def slot_by_name(self, slot_name: str) -> Optional[FlowSlot]:
        """
        职责：根据槽位名字获取流程槽位对象
        :param slot_name:
        :return:
        """

        return self.slots.get(slot_name)
